"""Checked shared browser assets. No HTTP framework, filesystem mount or product fallback."""
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import stat
from types import MappingProxyType
from typing import Mapping, NamedTuple


# The reviewed 4.2.0 distribution is exposed through two role-scoped wheel paths.
_CHART_SHA256 = '46fc69534ec098f095bbcd1d9a26d693d39a8b9eeff7343536765b3dd28c2bdf'

BROWSER_MANIFEST = MappingProxyType({
    'webtrade/app.js': '448c2ac2e9186a975644b3e2ef089a5c66653c7d541ebd99001e5beee94a5bcf',
    'webtrade/assets/apple-touch-icon.png': '44385414eba01154a3e5d21d27ee76ecccda7e219a9347126d7d90605407a5da',
    'webtrade/assets/favicon-16x16.png': 'f7be8aecc1099aa10a34769fe9ad2f1a9fe994e2d241fbb5300409a8bdcfc982',
    'webtrade/assets/favicon-32x32.png': 'ccf5445993bc856e8c93db7ffc64144005ef50890bab6f87038728981bbc60c3',
    'webtrade/assets/webtrade-icon-512.png': '63ae9709b4be8e4584cf55cdb710e478117c088368537fc8a6db5c635b30d1d7',
    'webtrade/chart_scale.js': 'c588b4bd04692ccc07f29d884120fdff8f788eaaa1c79ee57d50d5eafa622203',
    'webtrade/index.html': 'ee2a0e3845bb1be566dac2272e5ef61e0a5f88891c6aa8a2be0c601ff180f3b7',
    'webtrade/lightweight-charts.standalone.production.js': _CHART_SHA256,
    'webtrade/operation-receipts.js': 'c0de168085395b860d0cc07c75ab2d52eb468ea807ea20a65621a62cd18aa61a',
    'webtrade/style.css': '7b14f5b5ef00c055db22a3f4ff89809d745034cbcf0382fb522f54010591fa0a',
    'webtrade2/app.js': '7fe66a76c699e5345d7d0ec7b6afeace312348cb0f3439feaaf0e01269034782',
    'webtrade2/index.html': 'f43ebfba63ca425b02aabb0523d3501c966eeeae00c06f8ef1173989674da753',
    'webtrade2/lightweight-charts.standalone.production.js': _CHART_SHA256,
    'webtrade2/operation-receipts.js': 'c0de168085395b860d0cc07c75ab2d52eb468ea807ea20a65621a62cd18aa61a',
    'webtrade2/style.css': '6b31396e9a5d4271b8bc981641d64ebe1327ca2efd1ef14f4bd69d5af0fa4b84',
})


class BrowserResourceError(ValueError):
    """The installed browser resource tree is not the reviewed tree."""


class CheckedResource(NamedTuple):
    body: bytes
    media_type: str
    modified_at: float

    def response(self, factory):
        """Construct a body response (e.g. Starlette Response); never return a path."""
        return factory(content=self.body, media_type=self.media_type)


def _directory(stack, name, parent=None):
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    return fd


_MEDIA = {'html': 'text/html', 'png': 'image/png', 'css': 'text/css', 'js': 'application/javascript'}
_MAX_BYTES = 1 << 20  # Bound reads even for a corrupt or concurrently growing file.


def _collect(fd, prefix, assets):
    names = {key[len(prefix):].split('/', 1)[0] for key in BROWSER_MANIFEST if key.startswith(prefix)}
    actual = set(os.listdir(fd))
    if actual != names:
        raise BrowserResourceError(f'wrong entries in {prefix or "browser_assets"}: {sorted(actual ^ names)}')
    for name in sorted(names):
        key = prefix + name
        if key not in BROWSER_MANIFEST:
            with ExitStack() as stack:
                _collect(_directory(stack, name, fd), key + '/', assets)
            continue
        # Open relative to the already pinned parent, not a pre-checked path.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=fd), 'rb') as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise BrowserResourceError(f'not a regular file: {key}')
            body = stream.read(_MAX_BYTES + 1)
        if len(body) > _MAX_BYTES or sha256(body).hexdigest() != BROWSER_MANIFEST[key]:
            raise BrowserResourceError(f'wrong bytes: {key}')
        assets[key] = CheckedResource(body, _MEDIA[key.rsplit('.', 1)[1]], metadata.st_mtime)


def load_browser_resources() -> Mapping[str, CheckedResource]:
    """Verify the complete installed asset tree or raise BrowserResourceError.

    The wheel/code and its installation parent must be trusted independently.
    The immutable result needs no filesystem access to respond to a request.
    """
    assets = {}
    try:
        with ExitStack() as stack:
            package = _directory(stack, Path(__file__).parent)
            root = _directory(stack, 'browser_assets', package)
            _collect(root, '', assets)
    except OSError as exc:
        raise BrowserResourceError(f'cannot read installed browser resources: {exc}') from exc
    return MappingProxyType(assets)
