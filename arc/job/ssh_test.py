#!/usr/bin/env python3
# encoding: utf-8

"""
This module contains unit tests of the arc.job.ssh module
"""

import unittest
from unittest import mock

import paramiko

import arc.job.ssh as ssh


class TestSSH(unittest.TestCase):
    """
    Contains unit tests for the SSH module
    """

    def test_check_job_status_in_stdout(self):
        """Test checking the job status in stdout"""
        # OGE
        stdout_1 = """job-ID  prior   name       user         state submit/start at     queue                          slots ja-task-ID 
-----------------------------------------------------------------------------------------------------------------
 582682 0.45451 a9654      alongd       e     04/17/2019 16:22:14 long5@node93.cluster              48
 588334 0.45451 pf1005a    alongd       r     05/07/2019 16:24:31 long3@node67.cluster              48
 588345 0.45451 a14121     alongd       r     05/08/2019 02:11:42 long3@node69.cluster              48    """
        status1 = ssh.check_job_status_in_stdout(job_id=588345, stdout=stdout_1, server='server1')
        self.assertEqual(status1, 'running')
        status2 = ssh.check_job_status_in_stdout(job_id=582682, stdout=stdout_1, server='server1')
        self.assertEqual(status2, 'errored')
        status3 = ssh.check_job_status_in_stdout(job_id=582600, stdout=stdout_1, server='server1')
        self.assertEqual(status3, 'done')

        # HTCondor
        stdout_2 = ['5231.0 R 10 7885 a20596 130',
                    '5232.0 R 10 7885 a20597 130',
                    '5233.0 R 10 7885 a20598 130',
                    '5241.0 P 10 7885 a20616 0']
        status1 = ssh.check_job_status_in_stdout(job_id=5231, stdout=stdout_2, server='local')
        self.assertEqual(status1, 'running')
        status1 = ssh.check_job_status_in_stdout(job_id=5241, stdout=stdout_2, server='local')
        self.assertEqual(status1, 'running')
        status1 = ssh.check_job_status_in_stdout(job_id=4000, stdout=stdout_2, server='local')
        self.assertEqual(status1, 'done')



class TestSSHConnectHardening(unittest.TestCase):
    """Host-key policy selection and retry scoping in SSHClient._connect()."""

    SERVER = {'address': 'host.example.edu', 'un': 'user', 'key': '/dev/null',
              'cluster_soft': 'PBS'}

    def _connect_with(self, server_cfg, connect_side_effect=None):
        """Run _connect() against a fake paramiko, returning (fake_client, exception)."""
        fake = mock.MagicMock()
        if connect_side_effect is not None:
            fake.connect.side_effect = connect_side_effect
        raised = None
        with mock.patch.object(ssh, 'servers', {'srv': server_cfg}), \
                mock.patch.object(ssh.paramiko, 'SSHClient', return_value=fake):
            client = ssh.SSHClient('srv')
            try:
                client._connect()
            except BaseException as exc:  # BaseException: the point is that interrupts escape _connect()
                raised = exc
        return fake, raised

    def _policy_used(self, fake):
        return type(fake.set_missing_host_key_policy.call_args[0][0])

    def test_default_policy_warns_rather_than_adding_silently(self):
        """Unknown host keys must not be added silently by default."""
        fake, _ = self._connect_with(dict(self.SERVER))
        self.assertIs(self._policy_used(fake), paramiko.WarningPolicy)

    def test_strict_host_key_checking_rejects_unknown_hosts(self):
        """strict_host_key_checking opts into refusing unknown hosts."""
        fake, _ = self._connect_with(dict(self.SERVER, strict_host_key_checking=True))
        self.assertIs(self._policy_used(fake), paramiko.RejectPolicy)

    def test_configured_key_is_offered_as_the_identity(self):
        """The key must reach connect() as key_filename, not only host keys."""
        fake, _ = self._connect_with(dict(self.SERVER))
        self.assertEqual(fake.connect.call_args.kwargs['key_filename'], '/dev/null')

    def test_transport_error_is_retried_once(self):
        """A banner/reset SSHException retries, matching the documented flake."""
        fake, raised = self._connect_with(
            dict(self.SERVER),
            connect_side_effect=[paramiko.SSHException('Error reading SSH protocol banner'), None])
        self.assertIsNone(raised)
        self.assertEqual(fake.connect.call_count, 2)

    def test_keyboard_interrupt_is_not_swallowed(self):
        """The retry must not catch KeyboardInterrupt, as a bare except did."""
        fake, raised = self._connect_with(dict(self.SERVER),
                                          connect_side_effect=KeyboardInterrupt())
        self.assertIsInstance(raised, KeyboardInterrupt)
        self.assertEqual(fake.connect.call_count, 1, 'must not retry after an interrupt')

    def test_second_transport_failure_propagates(self):
        """If the retry also fails, the error surfaces rather than being hidden."""
        fake, raised = self._connect_with(
            dict(self.SERVER),
            connect_side_effect=[paramiko.SSHException('first'), paramiko.SSHException('second')])
        self.assertIsInstance(raised, paramiko.SSHException)
        self.assertEqual(fake.connect.call_count, 2)


class TestSSHOptionalKey(unittest.TestCase):
    """``servers[...]['key']`` is optional, for ssh-agent and default-key-path authentication."""

    SERVER = {'address': 'host.example.edu', 'un': 'user', 'cluster_soft': 'PBS'}

    def _client(self, server_cfg):
        """Instantiate an SSHClient against ``server_cfg`` without touching the network."""
        with mock.patch.object(ssh, 'servers', {'srv': server_cfg}):
            return ssh.SSHClient('srv')

    def _key_filename_used(self, server_cfg):
        """Return the ``key_filename`` that _connect() hands to paramiko."""
        fake = mock.MagicMock()
        with mock.patch.object(ssh, 'servers', {'srv': server_cfg}), \
                mock.patch.object(ssh.paramiko, 'SSHClient', return_value=fake):
            ssh.SSHClient('srv')._connect()
        return fake.connect.call_args.kwargs['key_filename']

    def test_configured_key_is_stored(self):
        """A configured key is still read off the server settings."""
        self.assertEqual(self._client(dict(self.SERVER, key='/dev/null')).key, '/dev/null')

    def test_configured_key_is_forwarded_as_key_filename(self):
        """A configured key is offered to paramiko as the connection identity."""
        self.assertEqual(self._key_filename_used(dict(self.SERVER, key='/dev/null')), '/dev/null')

    def test_missing_key_does_not_raise(self):
        """A server entry without a key must not raise a KeyError on instantiation."""
        self.assertIsNone(self._client(dict(self.SERVER)).key)

    def test_missing_key_is_not_offered_as_an_identity(self):
        """Without a key, paramiko must be free to fall back to the agent and default keys."""
        self.assertIsNone(self._key_filename_used(dict(self.SERVER)))

    def test_empty_key_is_treated_as_unset(self):
        """An empty key path is not a usable identity, and must not be handed to paramiko."""
        self.assertIsNone(self._client(dict(self.SERVER, key='')).key)
        self.assertIsNone(self._key_filename_used(dict(self.SERVER, key='')))


if __name__ == '__main__':
    unittest.main(testRunner=unittest.TextTestRunner(verbosity=2))
