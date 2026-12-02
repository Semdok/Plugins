"""Cradle runner for the Semdok Cradle plugin.

    cradle_runner.py setup <home>          prepare <home>: x64 Python 3.10, Cradle's source, its packages and model files
                                           (any Python 3.8+ can run this)
    cradle_runner.py game-models <home>    add the GroundingDINO weights the game set-ups need (first game run only)
    cradle_runner.py run <home> @<json>    run one task with the prepared Python; <json> holds the request

Cradle (https://github.com/BAAI-Agents/Cradle, MIT) is installed unchanged at a pinned commit. The Semdok key arrives in
SEMDOK_CRADLE_API_KEY and is never written to disk. Progress lines start with "CRADLE_PROGRESS ", the result with
"CRADLE_RESULT ".
"""
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

CRADLE_COMMIT = 'd7752fccf890d8d3818cd1d435f3705f604a1339'
CRADLE_REPO = 'BAAI-Agents/Cradle'
# Cradle's GroundingDINO wheel is built for CPython 3.10 on x64 Windows; on Windows on Arm it runs under x64 emulation.
PYTHON = {
    'url': 'https://github.com/astral-sh/python-build-standalone/releases/download/20260901/'
           'cpython-3.10.21%2B20260901-x86_64-pc-windows-msvc-install_only_stripped.tar.gz',
    'sha256': '423464e7b3951317c7888fb890a9fa5f6a9d4e0ff71eb1b865b316eaaf63717d',
}
# Cradle's own requirements, minus Segment Anything (installed below from a pinned archive, since pip would need git).
PACKAGES = [
    'ahk==1.7.6', 'ahk-binary==2023.9.0', 'backoff==2.2.1', 'openai==1.2.3', 'httpx==0.27.2', 'python-dotenv==1.0.0',
    'numpy==1.24.3', 'tiktoken==0.5.1', 'colorama', 'pyautogui==0.9.54', 'pydirectinput==1.0.4',
    'opencv-python==4.8.1.78', 'opencv-contrib-python==4.8.1.78', 'pillow>=10.3.0', 'Multi-Template-Matching==1.6.6',
    'imageio[ffmpeg]', 'mss==9.0.1', 'aiohttp', 'easyocr==1.7.1', 'spacy==3.7.2', 'chardet==5.2.0', 'matplotlib==3.9.1.post1',
    'supervision==0.21.0', 'pywin32', 'dataclass_wizard==0.22.3', 'dill==0.3.8', 'anthropic',
]
TORCH = ['torch==2.1.1+cpu', 'torchvision==0.16.1+cpu']
TORCH_INDEX = 'https://download.pytorch.org/whl/cpu'
SEGMENT_ANYTHING = ('segment-anything @ https://github.com/facebookresearch/segment-anything/archive/'
                    'dca509fe793f601edb92606367a655c15ac00fdf.zip')
# Cradle loads spaCy's large English model by name; this release matches spacy 3.7.
SPACY_MODEL = ('en_core_web_lg @ https://github.com/explosion/spacy-models/releases/download/en_core_web_lg-3.7.1/'
               'en_core_web_lg-3.7.1-py3-none-any.whl')
SAM_MODEL = {
    'name': 'sam_vit_h_4b8939.pth',
    'url': 'https://dl.fbaipublicfiles.com/segment_anything/sam_vit_h_4b8939.pth',
    'size': 2564550879,
}
GROUNDING_DINO_MODEL = {
    'name': 'groundingdino_swinb_cogcoor.pth',
    'url': 'https://github.com/IDEA-Research/GroundingDINO/releases/download/v0.1.0-alpha2/groundingdino_swinb_cogcoor.pth',
}
# Folders of Cradle's repository the agent needs; the rest is the project website, videos and demos.
KEEP = ('cradle/', 'conf/', 'res/', 'cache/', 'deps/', 'runner.py', 'requirements.txt', 'LICENSE', '__init__.py')
SKIP = ('res/capcut/videos/', 'docs/')
STAMP = 'ready.json'
STAMP_VERSION = 2


def progress(message):
    print(f'CRADLE_PROGRESS {message}', flush=True)


def python_exe(home):
    return home / 'python' / 'python' / 'python.exe'


def cradle_dir(home):
    return home / 'cradle'


def download(url, target, expected_size=None, sha256=None, label=None, attempts=8):
    """Download url to target through a .part file. A stalled or dropped connection (60 s without data) resumes where it
    stopped, with an HTTP range request, up to `attempts` times. Size or checksum are checked when given."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + '.part')
    last_progress = 0.0
    if expected_size == 0:
        part.write_bytes(b'')
        attempts = 0
    for attempt in range(1, attempts + 1):
        have = part.stat().st_size if part.exists() else 0
        if expected_size is not None and have == expected_size:
            break
        headers = {'user-agent': 'semdok-cradle-plugin'}
        if have:
            headers['range'] = f'bytes={have}-'
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                resumed = have > 0 and response.status == 206
                total = int(response.headers.get('content-length') or 0) + (have if resumed else 0)
                done = have if resumed else 0
                with open(part, 'ab' if resumed else 'wb') as out:
                    while True:
                        chunk = response.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if label and total and time.time() - last_progress > 10:
                            last_progress = time.time()
                            progress(f'{label}: {done * 100 // total}% of {total // (1 << 20)} MB')
            break
        except (OSError, TimeoutError) as error:  # urllib errors are OSErrors
            if attempt == attempts:
                raise RuntimeError(f'downloading {target.name} failed after {attempts} tries: {error}') from error
            progress(f'Download of {target.name} interrupted ({error}); resuming...')
            time.sleep(min(30, 3 * attempt))
    if expected_size is not None and part.stat().st_size != expected_size:
        part.unlink()
        raise RuntimeError(f'{target.name} downloaded incompletely')
    if sha256 is not None and hashlib.sha256(part.read_bytes()).hexdigest() != sha256:
        part.unlink()
        raise RuntimeError(f'{target.name} failed its checksum check')
    part.replace(target)


def ensure_python(home):
    exe = python_exe(home)
    if exe.exists():
        return exe
    progress('Downloading Python 3.10 (x64)...')
    archive = home / 'python.tar.gz'
    download(PYTHON['url'], archive, sha256=PYTHON['sha256'])
    shutil.rmtree(home / 'python', ignore_errors=True)
    with tarfile.open(archive) as tar:
        tar.extractall(home / 'python', filter='data')
    archive.unlink()
    return exe


def ensure_cradle(home):
    root = cradle_dir(home)
    marker = root / '.semdok-commit'
    if marker.exists() and marker.read_text().strip() == CRADLE_COMMIT:
        return root
    progress('Downloading Cradle (pinned version)...')
    api = f'https://api.github.com/repos/{CRADLE_REPO}/git/trees/{CRADLE_COMMIT}?recursive=1'
    with urllib.request.urlopen(urllib.request.Request(api, headers={'user-agent': 'semdok-cradle-plugin'}), timeout=120) as r:
        tree = json.load(r)
    if tree.get('truncated'):
        raise RuntimeError('the Cradle file list came back incomplete; try again later')
    files = [item for item in tree['tree'] if item['type'] == 'blob'
             and item['path'].startswith(KEEP) and not item['path'].startswith(SKIP)]
    staging = home / 'cradle.download'
    shutil.rmtree(staging, ignore_errors=True)
    for index, item in enumerate(files):
        url = f'https://raw.githubusercontent.com/{CRADLE_REPO}/{CRADLE_COMMIT}/{item["path"]}'
        download(url, staging / item['path'], expected_size=item.get('size'))
        if index % 100 == 0:
            progress(f'Downloading Cradle: {index}/{len(files)} files')
    (staging / '.semdok-commit').write_text(CRADLE_COMMIT)
    shutil.rmtree(root, ignore_errors=True)
    staging.replace(root)
    return root


def pip(py, *args):
    subprocess.run([str(py), '-m', 'pip', 'install', '--disable-pip-version-check', '--no-input', '-q', '--retries', '10', '--timeout', '60', '--prefer-binary', *args], check=True)


def setup(home):
    if sys.platform != 'win32':
        raise RuntimeError('Cradle runs on Windows only (it drives the desktop with Windows input APIs)')
    home.mkdir(parents=True, exist_ok=True)
    stamp = home / STAMP
    if stamp.exists() and json.loads(stamp.read_text()).get('version') == STAMP_VERSION \
            and json.loads(stamp.read_text()).get('commit') == CRADLE_COMMIT and python_exe(home).exists():
        progress('Cradle is already installed.')
        return
    py = ensure_python(home)
    root = ensure_cradle(home)
    progress('Installing PyTorch (CPU build, about 200 MB)...')
    pip(py, '--index-url', TORCH_INDEX, '--extra-index-url', 'https://pypi.org/simple', *TORCH)
    progress("Installing Cradle's packages (about 1.5 GB, first time only)...")
    pip(py, *PACKAGES)
    pip(py, SEGMENT_ANYTHING)
    progress('Installing the spaCy English model (about 560 MB)...')
    pip(py, SPACY_MODEL)
    wheel = root / 'deps' / 'groundingdino-0.1.0-cp310-cp310-win_amd64.whl'
    if wheel.exists():
        pip(py, '--no-deps', str(wheel))
        pip(py, 'transformers==4.38.2', 'timm==0.9.16', 'addict', 'yapf', 'pycocotools')
    sam = root / 'cache' / SAM_MODEL['name']
    if not sam.exists() or sam.stat().st_size != SAM_MODEL['size']:
        progress('Downloading the Segment Anything model (2.4 GB, first time only)...')
        download(SAM_MODEL['url'], sam, expected_size=SAM_MODEL['size'], label='Segment Anything model')
    progress('Checking the installation...')
    subprocess.run([str(py), '-c', 'import openai, pyautogui, pydirectinput, torch, segment_anything, cv2, mss, spacy; spacy.load("en_core_web_lg")'], check=True,
                   cwd=str(root))
    stamp.write_text(json.dumps({'version': STAMP_VERSION, 'commit': CRADLE_COMMIT, 'python': '3.10.21'}))
    progress('Cradle is ready.')


def game_models(home):
    target = cradle_dir(home) / 'cache' / GROUNDING_DINO_MODEL['name']
    if target.exists() and target.stat().st_size > 100_000_000:
        return
    progress('Downloading the GroundingDINO model the games need (about 900 MB, first time only)...')
    download(GROUNDING_DINO_MODEL['url'], target, label='GroundingDINO model')


def run(home, request_arg):
    request = json.loads(Path(request_arg[1:]).read_text(encoding='utf-8')) if request_arg.startswith('@') else json.loads(request_arg)
    root = cradle_dir(home)
    main = Path(__file__).with_name('cradle_main.py')
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'OPENAI_BASE_URL': request['base_url'],
           'SEMDOK_CRADLE_REQUEST': json.dumps(request), 'PYTHONPATH': str(root),
           # Cradle drives windows through AutoHotkey; ahk-binary installs it next to Python's scripts.
           'AHK_PATH': str(python_exe(home).parent / 'Scripts' / 'AutoHotkey.exe')}
    # The wrapper prints the result line itself; this process passes its output through.
    completed = subprocess.run([str(python_exe(home)), '-u', str(main)], cwd=str(root), env=env)
    sys.exit(completed.returncode)


def main():
    command, home = sys.argv[1], Path(sys.argv[2])
    if command == 'setup':
        setup(home)
    elif command == 'game-models':
        game_models(home)
    elif command == 'run':
        run(home, sys.argv[3])
    else:
        raise SystemExit(f'unknown command {command}')


if __name__ == '__main__':
    main()
