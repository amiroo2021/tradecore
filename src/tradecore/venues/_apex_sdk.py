"""Per-client private Unix socketpair, never a service or a second execution authority.

The caller owns the client lifetime. Only concurrent ticker reads fan out. No
pickle, listeners, credentials on argv, reconnect, or in-process SDK fallback.
"""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from importlib import metadata
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
from types import SimpleNamespace
import weakref

METHODS = frozenset("configs_v3 get_account_v3 get_account_balance_v3 create_order_v3 "
                    "delete_order_v3 create_batch_orders_v3 open_orders_v3 history_orders_v3 "
                    "ticker_v3 set_default_account_type use_primary_account _rwa_path _get "
                    "_get_api_credentials generate_rwa_api_v3 _derive_rwa_seed "
                    "_get_account_context _set_account_context".split())
READ = frozenset('configV3 accountV3 network_id rwa_account_type _default_account_type zk_seeds'.split())
WRITE = frozenset('api_key_credentials network_id rwa_zk_seeds'.split())
MAX = 32 * 1024 * 1024


def _send(sock, obj):
    data = json.dumps(obj, allow_nan=False, separators=(',', ':')).encode()
    if len(data) > MAX:
        raise ValueError('Oversize Apex frame')
    sock.sendall(struct.pack('!I', len(data)) + data)


def _read(sock):
    def exact(n):
        parts = bytearray()
        while len(parts) < n:
            chunk = sock.recv(min(n - len(parts), 65536))
            if not chunk:
                raise EOFError('Apex worker closed')
            parts.extend(chunk)
        return parts
    size, = struct.unpack('!I', exact(4))
    if not 0 < size <= MAX:
        raise ValueError('Invalid Apex frame')
    return json.loads(exact(size))


def _stop(control, proc):
    control.close()
    if proc.poll() is None:
        proc.kill()
    proc.wait()


class _Client:
    def __init__(self):
        exe = os.environ.get('TRADECORE_APEX_SDK_PYTHON', '')
        if not os.path.isabs(exe) or not os.access(exe, os.X_OK):
            raise RuntimeError('Configure an isolated Apex SDK interpreter')
        control, child = socket.socketpair(type=socket.SOCK_SEQPACKET)
        control.settimeout(60)
        try:
            with child:
                proc = subprocess.Popen([exe, '-IB', __file__, str(child.fileno())],
                    pass_fds=(child.fileno(),), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, cwd='/', env={k: os.environ[k] for k in
                    ('HTTPS_PROXY','HTTP_PROXY','NO_PROXY','https_proxy','http_proxy','no_proxy',
                     'SSL_CERT_FILE','REQUESTS_CA_BUNDLE','HOME') if k in os.environ})
        except BaseException:
            control.close()
            raise
        self._control = control
        self._close = weakref.finalize(self, _stop, control, proc)
        self._methods = frozenset(self._rpc('ready'))

    def _rpc(self, action, *payload):
        if not self._close.alive:
            raise RuntimeError('Apex SDK unavailable; no retry')
        try:
            with _pair() as (local, remote):
                local.settimeout(60)
                socket.send_fds(self._control, [b'R'], [remote.fileno()])
                remote.close()
                _send(local, [action, *payload]); ok, result = _read(local)
        except (OSError, EOFError, ValueError) as exc:
            self._close()
            raise RuntimeError('Isolated Apex SDK connection lost; outcome unknown, no retry') from exc
        if not ok:
            if result == 'AttributeError':
                raise AttributeError('Apex SDK attribute unavailable')
            raise RuntimeError(result)
        return result

    def _call(self, name, *args, **kwargs):
        if name == 'create_batch_orders_v3':
            models, = args
            args = ([{k: getattr(m, k) for k in m.__slots__} for m in models],)
        return self._rpc('call', name, args, kwargs)

    def __getattr__(self, name):
        if name in READ:
            return self._rpc('get', name)
        if name in self._methods:
            return partial(self._call, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in WRITE:
            self._rpc('set', name, value)
        else:
            object.__setattr__(self, name, value)


def _pair():
    return contextmanager(_pair_generator)()


def _pair_generator():
    local, remote = socket.socketpair()
    with local, remote:
        yield local, remote


def open_client(credentials):
    client = _Client()
    try:
        client._rpc('init', {'api_key_credentials': {'key': credentials['api_key'],
                    'secret': credentials['api_secret'], 'passphrase': credentials['passphrase']},
                    'eth_private_key': credentials.get('l2_private_key'),
                    'zk_l2Key': credentials.get('l2_private_key'), 'zk_seeds': credentials.get('seeds')})
        return client
    except BaseException:
        client._close()
        raise


_LOCKED_WORKER_DISTRIBUTIONS = ('aiohappyeyeballs==2.7.1', 'aiohttp==3.14.5', 'aiosignal==1.4.0', 'annotated-types==0.8.0', 'apexomni==3.3.1', 'atomicwrites==1.4.1', 'attrs==26.1.0', 'bitarray==3.12.5', 'certifi==2026.11.20', 'charset-normalizer==3.5.3', 'ckzg==2.1.8', 'cytoolz==1.2.0', 'dateparser==1.0.0', 'distlib==0.4.4', 'ecdsa==0.16.0', 'eth-abi==5.0.1', 'eth-account==0.13.7', 'eth-hash==0.8.0', 'eth-keyfile==0.8.1', 'eth-keys==0.8.0', 'eth-rlp==3.0.0', 'eth-typing==5.2.1', 'eth-utils==5.3.1', 'filelock==3.32.7', 'frozenlist==1.8.0', 'hexbytes==1.3.1', 'idna==3.21', 'importlib-metadata==0.23', 'jsonschema==4.26.0', 'jsonschema-specifications==2025.9.1', 'lru-dict==1.4.1', 'mnemonic==0.21', 'more-itertools==11.2.1', 'mpmath==1.0.0', 'multidict==7.2.1', 'numpy==1.26.4', 'packaging==26.4', 'parsimonious==0.9.0', 'platformdirs==4.14.10', 'pluggy==0.13.1', 'propcache==0.5.4', 'protobuf==7.37.0', 'py==1.11.0', 'pycryptodome==3.24.1', 'pydantic==2.14.4', 'pydantic-core==2.50.5', 'pytest==4.6.11', 'python-dateutil==4.0.0', 'python-discovery==1.9.11', 'pytz==2026.6', 'referencing==0.37.0', 'regex==2026.12.8', 'requests==2.34.2', 'requests-mock==1.6.0', 'rlp==5.0.0', 'rpds-py==2026.9.1', 'setuptools==80.9.0', 'six==1.17.0', 'sympy==1.6', 'toml==0.10.2', 'toolz==1.2.0', 'tox==3.13.2', 'typing-extensions==4.16.0', 'typing-inspection==0.4.5', 'tzdata==2026.6', 'tzlocal==5.4.5', 'urllib3==2.8.0', 'virtualenv==21.17.1', 'wcwidth==0.9.6', 'web3==6.0.0', 'websocket-client==1.9.2', 'websockets==13.1', 'yarl==1.25.1', 'zipp==4.1.2')


def _load_sdk():
    if sys.prefix == sys.base_prefix:
        raise RuntimeError('Apex SDK requires a dedicated venv')
    for line in _LOCKED_WORKER_DISTRIBUTIONS:
        name, version = line.split('==')
        dist = metadata.distribution(name)
        if dist.version != version or not Path(dist.locate_file('')).resolve().is_relative_to(Path(sys.prefix).resolve()):
            raise RuntimeError('Apex SDK closure mismatch')
    from apexomni.constants import APEX_OMNI_HTTP_MAIN
    from apexomni.http_private_sign import HttpPrivateRwaSign
    # Constructor auto-registers an RWA account. The readiness check MUST NOT construct it.
    specimen = object.__new__(HttpPrivateRwaSign)
    specimen._set_account_context({'id': 'readiness'}, account_type='primary')
    specimen.set_default_account_type('primary')
    if specimen.accountV3 != {'id': 'readiness'}:
        raise RuntimeError('Apex SDK context check failed')
    return HttpPrivateRwaSign, APEX_OMNI_HTTP_MAIN


def _serve(control, cls, endpoint):
    client = None
    methods = sorted(k for k in METHODS if callable(getattr(cls, k, None)))

    def handle(channel, req):
        nonlocal client
        with channel:
            try:
                action, *p = req
                if action == 'ready':
                    value = methods
                elif action == 'init' and client is None:
                    client = cls(endpoint, **p[0]); client.set_default_account_type('primary'); value = None
                elif action == 'call' and p[0] in methods and client is not None:
                    name, args, kwargs = p
                    if name == 'create_batch_orders_v3':
                        args = [[SimpleNamespace(**row) for row in args[0]]]
                    value = getattr(client, name)(*args, **kwargs)
                elif action == 'get' and p[0] in READ and client is not None:
                    value = getattr(client, p[0])
                elif action == 'set' and p[0] in WRITE and client is not None:
                    setattr(client, *p); value = None
                else:
                    raise ValueError('Invalid request')
                _send(channel, [True, value])
            except Exception as exc:
                # Never forward raw SDK exceptions: they may contain signed requests.
                text = str(exc).lower()
                reason = ('Apex rate limit 429' if '429' in text or 'rate limit' in text else
                          'Apex order not found' if 'order not found' in text else type(exc).__name__)
                _send(channel, [False, reason])

    # Match the venue provider's existing per-request ceiling.
    with ThreadPoolExecutor(16) as pool:
        while True:
            msg, fds, _, _ = socket.recv_fds(control, 1, 1)
            if not msg:
                return
            if msg != b'R' or len(fds) != 1:
                raise ValueError('Invalid channel')
            channel = socket.socket(fileno=fds[0]); channel.settimeout(60)
            req = _read(channel)
            if req[:2] == ['call', 'ticker_v3']:
                pool.submit(handle, channel, req)
            else:
                handle(channel, req)


if __name__ == '__main__':
    with socket.socket(fileno=int(sys.argv[1])) as control:
        _serve(control, *_load_sdk())
