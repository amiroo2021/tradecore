"""A base install needs neither a product tree nor optional venue signing SDKs."""
import importlib
from pathlib import Path
import socket
import subprocess
import sys
import sysconfig
import tempfile
import unittest
from unittest.mock import patch


def probe(purelib):
    sys.path.append(str(purelib))
    for name in ('plugins', 'eth_account', 'eth_abi', 'web3', 'base58', 'nacl'):
        sys.modules[name] = None  # type: ignore[assignment]  # block even if extras are present
    from tradecore import canonical, venues
    assert Path(venues.__file__).resolve().is_relative_to(purelib)

    with patch.object(socket, 'getaddrinfo', side_effect=AssertionError('DNS')), \
         patch.object(socket.socket, 'connect', side_effect=AssertionError('network')):
        # These two public agents import their SDKs eagerly. Neither failure may
        # prevent engine import or require a signer for Bulk's balance path.
        for venue, absent in [('aster', 'eth_account'), ('vestmarkets', 'eth_abi')]:
            try:
                importlib.import_module('tradecore.venues.x_' + venue + '_agent')
            except ModuleNotFoundError as exc:
                assert exc.name and exc.name.split('.')[0] == absent, exc.name
            else:
                raise AssertionError('optional SDK unexpectedly available: ' + absent)

        from tradecore.venues import x_bulk_agent as bulk
        assert bulk.list_accounts() == []
        req = {'exchange': 'bulk', 'operation': 'balance', 'account': 'missing'}
        response = bulk.execute(req)
        assert isinstance(response, canonical.CanonicalResponse)
        assert not response.success and response.error and response.error.code == 'UNKNOWN_ACCOUNT'
        creds = {'account': 'paper'}
        payload = {'fullAccount': {'margin': {'totalMargin': '5'}}}
        with patch.object(bulk, '_account_query', return_value=payload) as query:
            response = bulk._balance(creds, 'paper')
        query.assert_called_once_with(creds, 'fullAccount')
        assert response.success and response.balance
        assert (response.balance.value, response.balance.unit) == ('5.00', 'USDC')


class BaseWheel(unittest.TestCase):
    def test_sdk_absence_is_local_to_the_venue_that_needs_it(self):
        # Fresh interpreter: other suites may have already imported every SDK.
        # -I -S ignores cwd, user site, .pth files and inherited import paths.
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run(
                [sys.executable, '-I', '-S', str(Path(__file__).resolve()), sysconfig.get_path('purelib')],
                env={'HOME': home, 'HERMES_HOME': home}, cwd=home, capture_output=True, text=True, timeout=20,
            )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    probe(Path(sys.argv[1]).resolve())
