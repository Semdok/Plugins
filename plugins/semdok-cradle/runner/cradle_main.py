"""Run one Cradle task for the Semdok Cradle plugin, inside Cradle's folder with the plugin's Python 3.10.

The request arrives in SEMDOK_CRADLE_REQUEST (JSON), the Semdok key in SEMDOK_CRADLE_API_KEY, the Semdok endpoint in
OPENAI_BASE_URL. Cradle itself is unchanged; this wrapper only configures it:
- writes the environment config with the user's task (Cradle reads tasks from its config files);
- runs Cradle's vision models on the CPU when there is no CUDA GPU (Cradle hard-codes "cuda");
- optionally replaces OpenAI embeddings (used only to rank Cradle's skills) with a local word-hashing embedding;
- limits the number of turns, and reports progress ("CRADLE_PROGRESS ") and the result ("CRADLE_RESULT ").
"""
import argparse
import ctypes
import hashlib
import importlib
import json
import math
import os
import re
import sys
import time
import traceback

# Cradle's packages live in the working folder (Cradle's checkout), not beside this script.
sys.path.insert(0, os.getcwd())
REQUEST = json.loads(os.environ['SEMDOK_CRADLE_REQUEST'])
STARTED = time.time()
EMBEDDING_DIM = 1536
GAMES = {'stardew_cultivation', 'stardew_farm_clearup', 'stardew_shopping', 'rdr2_main_storyline',
         'rdr2_open_ended_mission', 'skylines', 'dealers'}

state = {'turns': 0, 'success': None, 'subtask': '', 'reflection': '', 'history': '', 'errors': [], 'done': False}


def emit(kind, payload):
    print(f'{kind} {payload if isinstance(payload, str) else json.dumps(payload)}', flush=True)


def finish(code=0):
    result = {
        'done': state['done'], 'success': state['success'] is True, 'turns': state['turns'],
        'seconds': round(time.time() - STARTED), 'subtask': state['subtask'][-1500:], 'reflection': state['reflection'][-1500:],
        'history': state['history'][-3000:], 'errors': state['errors'][-8:], 'work_dir': state.get('work_dir', ''),
        'warnings': state.get('warnings', []),
    }
    emit('CRADLE_RESULT', result)
    sys.stdout.flush()
    os._exit(code)


def screen_warnings():
    warnings = []
    try:
        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        dpi = user32.GetDpiForSystem() if hasattr(user32, 'GetDpiForSystem') else 96
        if width < 1920 or height < 1080:
            warnings.append(f'Cradle expects a main screen of at least 1920x1080; this one is {width}x{height}.')
        if dpi != 120:
            warnings.append(f'Cradle is tuned for 125% display scaling; this screen is at {round(dpi / 96 * 100)}%.')
    except Exception:  # noqa: BLE001 - informational only
        pass
    return warnings


def cpu_instead_of_cuda():
    """Cradle loads its vision models with .to('cuda') and device='cuda'; send them to the CPU when there is no GPU."""
    import torch
    if torch.cuda.is_available():
        return False

    def fix(device):
        return 'cpu' if isinstance(device, str) and device.startswith('cuda') else device

    module_to, tensor_to, load = torch.nn.Module.to, torch.Tensor.to, torch.load

    def module_to_cpu(self, *args, **kwargs):
        return module_to(self, *[fix(a) for a in args], **{k: fix(v) for k, v in kwargs.items()})

    def tensor_to_cpu(self, *args, **kwargs):
        return tensor_to(self, *[fix(a) for a in args], **{k: fix(v) for k, v in kwargs.items()})

    def load_cpu(*args, **kwargs):
        kwargs.setdefault('map_location', 'cpu')
        return load(*args, **kwargs)

    torch.nn.Module.to = module_to_cpu
    torch.nn.Module.cuda = lambda self, *a, **k: self
    torch.Tensor.to = tensor_to_cpu
    torch.Tensor.cuda = lambda self, *a, **k: self
    torch.load = load_cpu
    return True


def local_embedding(text):
    """A deterministic 1536-dim bag-of-words embedding: enough to rank Cradle's skills by shared words."""
    vector = [0.0] * EMBEDDING_DIM
    for word in re.findall(r'[a-z0-9]+', (text or '').lower()):
        digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], 'little') % EMBEDDING_DIM
        vector[index] += 1.0 if digest[4] & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def use_local_embeddings():
    from cradle.provider.llm import openai as provider
    provider.OpenAIProvider.embed_documents = lambda self, texts, *a, **k: [local_embedding(t) for t in texts]
    provider.OpenAIProvider.embed_query = lambda self, text, *a, **k: local_embedding(text)
    provider.OpenAIProvider.get_embedding_dim = lambda self: EMBEDDING_DIM


def watch_logs():
    """Follow Cradle's log lines to report progress and decide success."""
    from cradle.log import Logger

    def tap(original, level):
        def write(self, message='', *args, **kwargs):
            text = str(message)
            if text.startswith('R: Subtask reasoning:') or 'Subtask_description' in text:
                state['subtask'] = text
            elif text.startswith('Self-reflection reason:'):
                state['reflection'] = text
            elif 'History summary' in text or text.startswith('R: History summary'):
                state['history'] = text
            elif 'Count turns:' in text:
                match = re.search(r'Count turns:\s*(\d+)', text)
                if match:
                    state['turns'] = int(match.group(1))
                    emit('CRADLE_PROGRESS', f'Turn {state["turns"]} done. {state["subtask"][-200:]}')
            if 'Task is considered successful' in text:
                state['done'], state['success'] = True, True
            elif 'Task has failed' in text:
                state['done'], state['success'] = True, False
            if level == 'error':
                state['errors'].append(text[:400])
            return original(self, message, *args, **kwargs)
        return write

    Logger.write = tap(Logger.write, 'write')
    Logger.error = tap(Logger.error, 'error')


def pin_endpoint(base_url):
    """Send every OpenAI-client request to the Semdok endpoint. Cradle's pinned openai 1.2.3 ignores OPENAI_BASE_URL and
    would otherwise call api.openai.com, with the Semdok key."""
    import openai
    for name in ('OpenAI', 'AsyncOpenAI'):
        cls = getattr(openai, name)
        original = cls.__init__

        def init(self, *args, _original=original, **kwargs):
            kwargs['base_url'] = base_url
            _original(self, *args, **kwargs)
        cls.__init__ = init
    probe = openai.OpenAI(api_key='probe')
    if str(probe.base_url).rstrip('/') != base_url.rstrip('/'):
        raise RuntimeError(f'the model endpoint could not be set to {base_url}')


def lazy_grounding_dino():
    """Cradle builds GroundingDINO when its modules are imported, though only the games use it: load it on first use."""
    try:
        import groundingdino.util.inference as inference
    except Exception:  # noqa: BLE001 - not installed: Cradle copes without it
        return
    load = inference.load_model

    class Deferred:
        def __init__(self, *args, **kwargs):
            self._args, self._kwargs, self._model = args, kwargs, None

        def __getattr__(self, name):
            if self._model is None:
                self._model = load(*self._args, **self._kwargs)
            return getattr(self._model, name)

        def __call__(self, *args, **kwargs):
            if self._model is None:
                self._model = load(*self._args, **self._kwargs)
            return self._model(*args, **kwargs)

    inference.load_model = lambda *args, **kwargs: Deferred(*args, **kwargs)


def skip_segment_anything():
    """Cradle loads Segment Anything (2.4 GB) at start and its app runner always reads the numbered-region map it makes.
    When it is switched off, skip loading it and hand Cradle the plain screenshot with an empty map: the model then
    clicks by screen position (Cradle's click_at_position skill)."""
    import shutil
    from cradle.provider import sam_provider

    def init(self):
        self.sam_model = self.sam_predictor = self.sam_mask_generator = self.ocr_extractor = None

    def plain_screenshot(self, screenshot_path):
        som_path = screenshot_path.replace('.jpg', '_som.jpg')
        shutil.copyfile(screenshot_path, som_path)
        return som_path, {}

    sam_provider.SamProvider.__init__ = init
    sam_provider.SamProvider.calc_and_plot_som_results = plain_screenshot


def main():
    env_name = REQUEST['env']
    os.environ['SEMDOK_CRADLE_PROVIDER'] = '1'
    state['warnings'] = screen_warnings()
    if env_name in GAMES:
        import torch
        if not torch.cuda.is_available():
            state['errors'].append('Cradle\'s game set-ups need an NVIDIA GPU with CUDA; this computer has none.')
            finish(2)

    # Provider config: the Semdok endpoint (OPENAI_BASE_URL) with the key in SEMDOK_CRADLE_API_KEY.
    provider_path = os.path.abspath('conf/semdok_openai_config.json')
    with open(provider_path, 'w', encoding='utf-8') as out:
        json.dump({'key_var': 'SEMDOK_CRADLE_API_KEY', 'emb_model': 'text-embedding-ada-002',
                   'comp_model': REQUEST['model'], 'is_azure': False}, out)
    # Environment config: Cradle's own, with the user's task as task 1 and the safety rules attached.
    with open(f'conf/env_config_{env_name}.json', encoding='utf-8') as source:
        env_config = json.load(source)
    task = REQUEST['task'].strip()
    if REQUEST.get('rules'):
        task = f'{task}\n\n{REQUEST["rules"]}'
    env_config['task_description_list'] = [{'id': 1, 'task_description': task, 'sub_task_description_list': []}]
    env_path = os.path.abspath('conf/semdok_env_config.json')
    with open(env_path, 'w', encoding='utf-8') as out:
        json.dump(env_config, out, ensure_ascii=False, indent=2)

    pin_endpoint(REQUEST['base_url'])
    lazy_grounding_dino()
    # The same imports as Cradle's runner.py: the config loader expects cradle.gameio to be loaded.
    from cradle.config import Config
    from cradle.gameio import GameManager  # noqa: F401
    from cradle.log import Logger  # noqa: F401
    config = Config()
    config.load_env_config(env_path)
    config.set_fixed_seed()
    config.max_turn_count = int(REQUEST.get('max_turns', 30))
    state['work_dir'] = config.work_dir
    on_cpu = cpu_instead_of_cuda()
    use_sam = REQUEST.get('use_sam', 'auto')
    real_sam = (use_sam == 'on') or (use_sam == 'auto' and not on_cpu)
    # Cradle's app runner always expects the region map, so its flag stays on; without the model the map is empty.
    config.use_sam_flag = True
    if not real_sam:
        skip_segment_anything()
    if on_cpu:
        state['warnings'].append('No NVIDIA GPU: Cradle runs its vision models on the CPU'
                                 + ('' if real_sam else ', with Segment Anything switched off') + '.')
    if REQUEST.get('local_embeddings', True):
        use_local_embeddings()
    watch_logs()

    runner_key = (config.env_shared_runner or config.env_short_name).lower()
    module = importlib.import_module(f'cradle.runner.{runner_key}_runner')
    emit('CRADLE_PROGRESS', f'Cradle started on {config.env_name}. Move the mouse into a screen corner to stop it at once.')
    module.entry(argparse.Namespace(llmProviderConfig=provider_path, embedProviderConfig=provider_path, envConfig=env_path))
    if not state['done']:
        state['done'] = True
    finish(0)


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except BaseException as error:  # noqa: BLE001 - every failure is reported in the result line
        name = type(error).__name__
        if name == 'FailSafeException':
            state['errors'].append('Stopped: the mouse was moved into a screen corner.')
        else:
            state['errors'].append(f'{name}: {error}')
            state['errors'].append(''.join(traceback.format_exc().splitlines(True)[-6:])[:1200])
        finish(1)
