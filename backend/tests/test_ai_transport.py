"""No real connections: DNS/IP/SNI and redirect/proxy contract tests."""
import socket
import unittest
from unittest import mock
import httpx
from app import ai_transport as transport
from app.ai_config import AIConfigError


def addresses(*items):
    return [(socket.AF_INET6 if ':' in ip else socket.AF_INET, socket.SOCK_STREAM, 6, '', (ip,443)) for ip in items]


class TransportTests(unittest.TestCase):
    def test_private_loopback_mapped_metadata_multicast_and_reserved_are_blocked(self):
        for ip in ['127.0.0.1','10.0.0.1','172.16.0.2','192.168.0.1','169.254.169.254',
                   '0.0.0.0','224.0.0.1','100.64.0.1','::1','fc00::1','fe80::1','::ffff:127.0.0.1',
                   '64:ff9b::c0a8:1','2002:7f00:1::']:
            with self.subTest(ip=ip), self.assertRaises(AIConfigError): transport.check_public_ip(ip)
        self.assertEqual(transport.check_public_ip('8.8.8.8'),'8.8.8.8')

    def test_mixed_public_private_dns_is_rejected_instead_of_choosing_public(self):
        with mock.patch.object(transport.socket,'getaddrinfo',return_value=addresses('8.8.8.8','127.0.0.1')):
            with self.assertRaises(AIConfigError): transport.resolve_public('api.example.com',443)

    def test_dns_failure_and_empty_result_are_safe_errors(self):
        for behavior in [[], OSError('synthetic-dns-secret')]:
            with mock.patch.object(transport.socket,'getaddrinfo',**({'side_effect':behavior} if isinstance(behavior,Exception) else {'return_value':behavior})):
                with self.assertRaises(AIConfigError) as error: transport.resolve_public('api.example.com',443)
                self.assertNotIn('synthetic-dns-secret',str(error.exception))

    def test_connection_is_pinned_and_keeps_original_host_and_tls_sni(self):
        sent = []
        def handle(request):
            sent.append(request); request.read(); return httpx.Response(200,json={'ok':True})
        with mock.patch.object(transport.socket,'getaddrinfo',return_value=addresses('8.8.8.8')):
            with transport.http_client('https://api.example.com:8443/v1/') as client:
                client._transport.inner.close(); client._transport.inner=httpx.MockTransport(handle)
                result=client.post('https://api.example.com:8443/v1/responses',content=b'synthetic-body',headers={'OpenAI-Organization':'synthetic-platform-org','OpenAI-Project':'synthetic-platform-project'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(sent[0].url.host,'8.8.8.8'); self.assertEqual(sent[0].headers['Host'],'api.example.com:8443')
        self.assertEqual(sent[0].extensions['sni_hostname'],'api.example.com')
        self.assertEqual(sent[0].content,b'synthetic-body')
        self.assertNotIn('OpenAI-Organization',sent[0].headers);self.assertNotIn('OpenAI-Project',sent[0].headers)

    def test_dns_is_checked_again_for_each_request_and_rebinding_is_blocked(self):
        with mock.patch.object(transport.socket,'getaddrinfo',side_effect=[addresses('8.8.8.8'),addresses('127.0.0.1')]):
            with transport.http_client('https://api.example.com/v1/') as client:
                client._transport.inner.close(); sent=[]
                client._transport.inner=httpx.MockTransport(lambda req: (sent.append(req) or httpx.Response(200)))
                client.post('https://api.example.com/v1/responses',content=b'test')
                with self.assertRaises(AIConfigError): client.post('https://api.example.com/v1/responses',content=b'test')
        self.assertEqual(len(sent),1)

    def test_redirect_does_not_send_any_request_to_its_location(self):
        sent=[]
        with mock.patch.object(transport.socket,'getaddrinfo',return_value=addresses('8.8.8.8')):
            with transport.http_client('https://api.example.com/v1/') as client:
                client._transport.inner.close()
                client._transport.inner=httpx.MockTransport(lambda req:(sent.append(req) or httpx.Response(302,headers={'Location':'http://169.254.169.254/'})))
                result=client.post('https://api.example.com/v1/responses',content=b'test')
                self.assertFalse(client.follow_redirects); self.assertFalse(client._trust_env)
        self.assertEqual(result.status_code,302); self.assertEqual(len(sent),1)

    def test_another_host_or_path_is_rejected_before_dns_or_headers_are_forwarded(self):
        with mock.patch.object(transport.socket,'getaddrinfo') as dns:
            with transport.http_client('https://api.example.com/v1/') as client:
                for url in ['https://another.example.com/v1/responses','https://api.example.com/admin','http://api.example.com/v1/responses']:
                    with self.assertRaises(AIConfigError): client.post(url,content=b'test')
        dns.assert_not_called()
