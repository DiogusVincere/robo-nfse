# -*- coding: utf-8 -*-
"""Seção 5: novas tentativas dos clientes dos web services, sem rede (sessões de mentira, sem dormir de verdade)."""
import unittest
from unittest import mock

try:
    from . import suporte
except ImportError:
    import suporte

robo = suporte.robo

FAULT = (b'<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body><soap:Fault>'
         b'<faultcode>soap:Client</faultcode><faultstring>Certificado nao autorizado</faultstring>'
         b'</soap:Fault></soap:Body></soap:Envelope>')


class _Resposta:
    def __init__(self, status=200, conteudo=b'<ok/>', headers=None):
        self.status_code, self.content, self.headers = status, conteudo, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f'HTTP {self.status_code}')


class _Sessao:
    """Devolve (ou levanta) os itens de `roteiro` em ordem, um por POST."""

    def __init__(self, roteiro):
        self.roteiro, self.posts = list(roteiro), 0

    def post(self, *_a, **_kw):
        self.posts += 1
        item = self.roteiro.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@mock.patch.object(robo.time, 'sleep')
class TestRetentativasSaoPaulo(unittest.TestCase):
    def test_passageiro_e_repetido_ate_dar_certo(self, dormir):
        sess = _Sessao([ConnectionError('caiu'), _Resposta(503), _Resposta(500, b'erro interno'), _Resposta(200)])
        r = robo.ClienteSaoPaulo()._post(sess, b'<x/>', 'ConsultaNFeRecebidas')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sess.posts, 4)
        self.assertEqual([c.args[0] for c in dormir.call_args_list], [10, 30, 60])

    def test_retry_after_maior_que_o_backoff_e_respeitado(self, dormir):
        sess = _Sessao([_Resposta(429, headers={'Retry-After': '45'}), _Resposta(200)])
        robo.ClienteSaoPaulo()._post(sess, b'<x/>', 'ConsultaNFeRecebidas')
        dormir.assert_called_once_with(45)

    def test_soap_fault_nao_e_repetido(self, dormir):
        sess = _Sessao([_Resposta(500, FAULT), _Resposta(200)])
        with self.assertRaises(RuntimeError) as cm:
            robo.ClienteSaoPaulo()._post(sess, b'<x/>', 'ConsultaNFeRecebidas')
        self.assertIn('Certificado nao autorizado', str(cm.exception))
        self.assertEqual(sess.posts, 1)
        dormir.assert_not_called()

    def test_desiste_depois_das_tentativas(self, dormir):
        sess = _Sessao([_Resposta(503)] * 4)
        with self.assertRaises(RuntimeError) as cm:
            robo.ClienteSaoPaulo()._post(sess, b'<x/>', 'ConsultaNFeRecebidas')
        self.assertIn('indisponível (503) depois de 4 tentativas', str(cm.exception))
        self.assertEqual(sess.posts, 4)

    def test_erro_definitivo_nao_e_repetido(self, dormir):
        sess = _Sessao([_Resposta(403), _Resposta(200)])
        with self.assertRaises(RuntimeError):
            robo.ClienteSaoPaulo()._post(sess, b'<x/>', 'ConsultaNFeRecebidas')
        self.assertEqual(sess.posts, 1)
        dormir.assert_not_called()


class _RespostaJson(_Resposta):
    def __init__(self, corpo, status=200):
        super().__init__(status)
        self._corpo = corpo

    def json(self):
        return self._corpo


class _SessaoNacional:
    """Sempre devolve um lote cheio (50 documentos) a partir do NSU pedido: a fila nunca acaba."""

    def get(self, url, **_kw):
        inicio = int(url.rsplit('/', 1)[1])
        return _RespostaJson({'LoteDFe': [{'NSU': inicio + i, 'ChaveAcesso': f'CH{inicio + i}', 'TipoDocumento': 'NFSE',
                                           'ArquivoXml': 'PE5GU2UvPg=='} for i in range(50)]})


@mock.patch.object(robo.time, 'sleep')
class TestLimiteNacional(unittest.TestCase):
    def test_avisa_quando_para_no_teto_com_documentos_pendentes(self, _dormir):
        cliente = robo.ClienteNacional()
        cliente.MAX_CHAMADAS = 2
        cert = robo.CertificadoA1(None, suporte.CNPJ_A, 'X', None)
        sessao = mock.MagicMock()
        sessao.__enter__.return_value = _SessaoNacional()
        with mock.patch.object(robo, 'sessao_mtls', return_value=sessao), \
                self.assertLogs(robo.log, 'WARNING') as logs:
            docs, ultimo = cliente.distribuir(cert, 'x', 0)
        self.assertEqual((len(docs), ultimo), (100, 100))
        self.assertIn('limite de 2 chamadas', '\n'.join(logs.output))


if __name__ == '__main__':
    unittest.main()
