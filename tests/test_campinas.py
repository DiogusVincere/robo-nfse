# -*- coding: utf-8 -*-
"""Campinas: arquivo de importação de serviços tomados (layout H/T da IMA) e as regras conferidas antes de gerar."""
import datetime as dt
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

try:
    from . import suporte
except ImportError:
    import suporte

import campinas

robo = suporte.robo
HOJE = dt.date(2026, 11, 30)
CNPJ_PREST = '11222333000181'                                          # CNPJ fictício válido
TABELA = {'010701': {'codigo_servico': '01070', 'cnae': '620150100', 'descricao': 'Suporte técnico'}}


def xml_nacional(numero='1234', cnpj=CNPJ_PREST, cmun='3550308', cep='01310100', lgr='AV PAULISTA',
                 v_serv='1000.00', aliq='5.00', iss='50.00', ret='1', trib='1', op_sn='1', compet='2026-10-01',
                 emissao='2026-10-15', ctrib='010701'):
    return (f'<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse"><infNFSe Id="NFS1"><nNFSe>{numero}</nNFSe>'
            f'<dhProc>{emissao}T10:00:00-03:00</dhProc><emit><CNPJ>{cnpj}</CNPJ><xNome>Prestador Exemplo Ltda</xNome>'
            f'<enderNac><xLgr>{lgr}</xLgr><nro>1000</nro><xBairro>Bela Vista</xBairro><cMun>{cmun}</cMun><UF>SP</UF>'
            f'<CEP>{cep}</CEP></enderNac></emit><valores><vBC>{v_serv}</vBC><pAliqAplic>{aliq}</pAliqAplic>'
            f'<vISSQN>{iss}</vISSQN></valores><DPS><infDPS><dhEmi>{emissao}T09:00:00-03:00</dhEmi>'
            f'<dCompet>{compet}</dCompet><prest><CNPJ>{cnpj}</CNPJ><regTrib><opSimpNac>{op_sn}</opSimpNac></regTrib>'
            f'</prest><serv><locPrest><cLocPrestacao>{cmun}</cLocPrestacao></locPrest><cServ><cTribNac>{ctrib}'
            f'</cTribNac><xDescServ>Suporte técnico em informática</xDescServ></cServ></serv><valores><vServPrest>'
            f'<vServ>{v_serv}</vServ></vServPrest><trib><tribMun><tribISSQN>{trib}</tribISSQN>'
            f'<tpRetISSQN>{ret}</tpRetISSQN><pAliq>{aliq}</pAliq></tribMun></trib></valores></infDPS></DPS>'
            f'</infNFSe></NFSe>')


def nota(xml, numero='1234', retencoes=None):
    n = suporte.nota(numero)
    n.xml = xml
    if retencoes is not None:
        n.retencoes = retencoes
    return n


class _Tabela(campinas.TabelaServicos):
    def __init__(self, dados=None):
        self.arquivo, self.dados, self.faltando = None, dict(TABELA if dados is None else dados), {}


class TestFormatacao(unittest.TestCase):
    def test_campos_cobrem_2955_posicoes_sem_buraco(self):
        pos = 1
        for n, _nome, _tp, pi, pf in campinas.CAMPOS:
            self.assertEqual(pi, pos, f'campo {n}')
            pos = pf + 1
        self.assertEqual(pos - 1, campinas.TAMANHO_T)

    def test_valores_e_aliquota(self):
        self.assertEqual(campinas.valor(Decimal('14965.2')), '14965.20       ')
        self.assertEqual(campinas.valor(Decimal('0')), '0' * 15)
        self.assertEqual(campinas.aliquota(Decimal('2')), '2.00 ')
        self.assertEqual(campinas.aliquota(None), '00000')
        self.assertEqual(campinas.num_esquerda('12/A', 5), '12   ')
        self.assertEqual(campinas.alfa('Ação\nteste', 8), 'Ação tes')

    def test_logradouro(self):
        self.assertEqual(campinas._separar_logradouro('AV PAULISTA'), ('AVENIDA', 'PAULISTA'))
        self.assertEqual(campinas._separar_logradouro('R. José Bonifácio'), ('RUA', 'José Bonifácio'))
        self.assertEqual(campinas._separar_logradouro('Jose Bonifacio'), ('', 'Jose Bonifacio'))

    def test_cpf_cnpj(self):
        self.assertTrue(campinas.cpf_cnpj_valido(CNPJ_PREST))
        self.assertTrue(campinas.cpf_cnpj_valido('52998224725'))
        self.assertFalse(campinas.cpf_cnpj_valido('11111111111111'))


class TestArquivo(unittest.TestCase):
    def test_registro_t_nas_posicoes_do_manual(self):
        ret = robo.Retencoes(inss=110.0, irrf=15.0)
        arq = campinas.gerar_arquivo([nota(xml_nacional(), retencoes=ret)], '123456', suporte.CNPJ_A, _Tabela(), HOJE)
        linhas = arq.texto.split('\r\n')
        self.assertEqual(linhas[0], 'H' + '123456'.ljust(30))
        t = linhas[1]
        self.assertEqual(len(t), 2955)
        campo = lambda pi, pf: t[pi - 1:pf]                                   # noqa: E731
        self.assertEqual(campo(1, 1), 'T')
        self.assertEqual(campo(2, 11), '15/10/2026')
        self.assertEqual(campo(12, 18), '10/2026')
        self.assertEqual(campo(19, 33), '1234'.ljust(15))
        self.assertEqual(campo(39, 40), 'OM')
        self.assertEqual(campo(42, 55), CNPJ_PREST)
        self.assertEqual(campo(226, 232), '3550308')
        self.assertEqual(campo(233, 235), 'NNN')                              # não Simples, não MEI, não estabelecido
        self.assertEqual(campo(236, 243), '01310100')
        self.assertEqual(campo(244, 268).strip(), 'AVENIDA')
        self.assertEqual(campo(455, 504).strip(), 'São Paulo')
        self.assertEqual(campo(505, 509), '01070')
        self.assertEqual(campo(510, 518), '620150100')
        self.assertEqual(campo(534, 536), 'LOC')
        self.assertEqual(campo(767, 770), '1RPP')                             # exigível, recolhe o prestador
        self.assertEqual(campo(771, 775), '5.00 ')
        self.assertEqual(campo(776, 790), '1000.00'.ljust(15))
        self.assertEqual(campo(881, 895), '110.00'.ljust(15))                 # INSS
        self.assertEqual(campo(896, 910), '15.00'.ljust(15))                  # IR
        self.assertEqual(campo(941, 955), '50.00'.ljust(15))
        self.assertTrue(campo(956, 2955).startswith('Suporte técnico'))
        self.assertEqual(linhas[2], '')                                       # termina com CRLF
        arq.texto.encode(campinas.CODIFICACAO)                                # cabe na codificação do arquivo

    def test_retido_sem_simples_deixa_aliquota_para_a_prefeitura(self):
        arq = campinas.gerar_arquivo([nota(xml_nacional(ret='2'))], '1', suporte.CNPJ_A, _Tabela(), HOJE)
        t = arq.texto.split('\r\n')[1]
        self.assertEqual((t[766:770], t[770:775]), ('1RNF', '00000'))         # regra 71

    def test_imunidade_e_nap(self):
        arq = campinas.gerar_arquivo([nota(xml_nacional(trib='2'))], '1', suporte.CNPJ_A, _Tabela(), HOJE)
        t = arq.texto.split('\r\n')[1]
        self.assertEqual((t[766:770], t[940:955]), ('5NAP', '0' * 15))        # regras 65/66

    def test_pendencias_ficam_fora_do_arquivo(self):
        casos = {
            'cnpj': nota(xml_nacional(cnpj='11111111111111'), '1'),
            'campinas': nota(xml_nacional(cmun='3509502'), '2'),
            'aliquota': nota(xml_nacional(aliq='1.50', iss='15.00'), '3'),
            'competencia': nota(xml_nacional(compet='2026-11-01', emissao='2026-10-15'), '4'),
            'futuro': nota(xml_nacional(emissao='2026-12-15', compet='2026-12-01'), '5'),
            'logradouro': nota(xml_nacional(lgr='JOSE BONIFACIO'), '6'),
            'servico': nota(xml_nacional(ctrib='999999'), '7'),
        }
        arq = campinas.gerar_arquivo(list(casos.values()), '1', suporte.CNPJ_A, tabela := _Tabela(), HOJE)
        self.assertEqual(arq.texto, '')
        motivos = {n.numero: ' | '.join(m) for n, m in arq.pendentes}
        self.assertIn('(15/16)', motivos['1'])
        self.assertIn('(27)', motivos['2'])
        self.assertIn('(72)', motivos['3'])
        self.assertIn('(6)', motivos['4'])
        self.assertIn('(4)', motivos['5'])
        self.assertIn('(24)', motivos['6'])
        self.assertIn('999999', motivos['7'])
        self.assertEqual(set(tabela.faltando), {'999999'})

    def test_repetida_e_soma_maior_que_valor(self):
        ret = robo.Retencoes(inss=900.0, irrf=200.0)
        arq = campinas.gerar_arquivo([nota(xml_nacional(), '1'), nota(xml_nacional(), '1'),
                                      nota(xml_nacional(numero='99'), '99', retencoes=ret)],
                                     '1', suporte.CNPJ_A, _Tabela(), HOJE)
        self.assertEqual(len(arq.incluidas), 1)
        self.assertEqual(sorted(' '.join(m) for _, m in arq.pendentes),
                         ['descontos + retenções + ISS retido maior que o valor da nota (62)',
                          'nota repetida no arquivo (74)'])

    def test_tipo_do_logradouro_pelo_cep_com_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            consultas = []
            ceps = campinas.TiposPorCep(Path(tmp) / 'cep.json',
                                        consultar=lambda c: consultas.append(c) or 'Avenida Brigadeiro Faria Lima')
            arq = campinas.gerar_arquivo([nota(xml_nacional(lgr='BRIG FARIA LIMA'), '1'),
                                          nota(xml_nacional(lgr='BRIG FARIA LIMA', numero='2'), '2')],
                                         '1', suporte.CNPJ_A, _Tabela(), HOJE, ceps=ceps)
            self.assertEqual(len(arq.incluidas), 2)
            self.assertEqual(consultas, ['01310100'])                             # uma consulta por CEP
            self.assertEqual(json.loads((Path(tmp) / 'cep.json').read_text('utf-8')), {'01310100': 'AVENIDA'})
            for t in arq.texto.split('\r\n')[1:3]:
                self.assertEqual(t[243:268].strip(), 'AVENIDA')                    # o tipo vai no campo 16
            vazio = campinas.TiposPorCep(Path(tmp) / 'cep2.json', consultar=lambda c: '')
            self.assertEqual(vazio.tipo('13000000'), '')
            self.assertFalse((Path(tmp) / 'cep2.json').exists())                  # resposta inútil não é guardada
            (Path(tmp) / 'ruim.json').write_text('{quebrado', 'utf-8')
            self.assertEqual(campinas.TiposPorCep(Path(tmp) / 'ruim.json', consultar=lambda c: 'Rua X').tipo('13000000'),
                             'RUA')                                               # cache corrompido não derruba
            sem_rede = campinas.TiposPorCep(None, consultar=lambda c: (_ for _ in ()).throw(OSError('sem rede')))
            self.assertEqual(sem_rede.tipo('01310100'), '')

    def test_intermediario_tpemit_e_data_de_emissao(self):
        arq = campinas.gerar_arquivo([nota(xml_nacional(ret='3'))], '1', suporte.CNPJ_A, _Tabela(), HOJE)
        self.assertIn('INTERMEDIÁRIO', ' '.join(arq.pendentes[0][1]))
        xml = xml_nacional().replace('<dCompet>', '<tpEmit>2</tpEmit><dCompet>').replace(
            '<prest><CNPJ>11222333000181</CNPJ>', '<prest><CNPJ>22333444000181</CNPJ>')
        self.assertEqual(campinas.dados_da_nota(xml).cpf_cnpj, '22333444000181')      # prestador do DPS, não o emit
        xml = xml_nacional().replace('2026-10-15T09:00', '2026-10-14T09:00')           # dhEmi ≠ dhProc
        self.assertEqual(campinas.dados_da_nota(xml).emissao, dt.date(2026, 10, 15))   # vale o dhProc da NFS-e

    def test_tabela_com_codigo_invalido_vira_pendencia(self):
        for ruim in ({'codigo_servico': '01.07', 'cnae': '620150100'}, {'codigo_servico': '01070', 'cnae': '6201501'},
                     {'codigo_servico': '123456', 'cnae': '620150100'}):
            arq = campinas.gerar_arquivo([nota(xml_nacional())], '1', suporte.CNPJ_A, _Tabela({'010701': ruim}), HOJE)
            self.assertEqual((arq.texto, len(arq.pendentes)), ('', 1), ruim)

    def test_modelo_do_que_falta_acumula_e_preserva_o_preenchido(self):
        with tempfile.TemporaryDirectory() as tmp:
            destino = Path(tmp) / 'faltando.json'
            t1 = _Tabela({})
            t1.buscar(campinas.dados_da_nota(xml_nacional(ctrib='170101')))
            t1.gravar_modelo_do_que_falta(destino)
            preenchido = json.loads(destino.read_text('utf-8'))
            preenchido['170101']['codigo_servico'] = '17010'
            destino.write_text(json.dumps(preenchido), 'utf-8')
            t2 = _Tabela({})                                                        # outra empresa, outro código
            t2.buscar(campinas.dados_da_nota(xml_nacional(ctrib='010501')))
            t2.gravar_modelo_do_que_falta(destino)
            modelo = json.loads(destino.read_text('utf-8'))
            self.assertEqual(sorted(modelo), ['010501', '170101'])
            self.assertEqual(modelo['170101']['codigo_servico'], '17010')

    def test_sem_inscricao_municipal(self):
        arq = campinas.gerar_arquivo([nota(xml_nacional())], '', suporte.CNPJ_A, _Tabela(), HOJE)
        self.assertEqual((arq.texto, len(arq.pendentes)), ('', 1))

    def test_csrf_somada_vai_em_outras_com_aviso(self):
        ret = robo.Retencoes(csrf=46.5, csrf_quais='PIS+COFINS+CSLL')
        arq = campinas.gerar_arquivo([nota(xml_nacional(), retencoes=ret)], '1', suporte.CNPJ_A, _Tabela(), HOJE)
        t = arq.texto.split('\r\n')[1]
        self.assertEqual(t[925:940], '46.50'.ljust(15))
        self.assertIn('outras retenções', arq.incluidas[0][1][0])

    def test_tabela_por_prestador_e_modelo_do_que_falta(self):
        with tempfile.TemporaryDirectory() as tmp:
            arq_tab = Path(tmp) / 'tab.json'
            arq_tab.write_text(json.dumps({f'010701|{CNPJ_PREST}': {'codigo_servico': '02000', 'cnae': '111111111'}}),
                               'utf-8')
            tab = campinas.TabelaServicos(arq_tab)
            d = campinas.dados_da_nota(xml_nacional())
            self.assertEqual(tab.buscar(d)['codigo_servico'], '02000')        # a específica vale mais
            outro = campinas.dados_da_nota(xml_nacional(ctrib='170101'))
            self.assertIsNone(tab.buscar(outro))
            modelo = tab.gravar_modelo_do_que_falta(Path(tmp) / 'faltando.json')
            self.assertEqual(json.loads(modelo.read_text('utf-8')),
                             {'170101': {'codigo_servico': '', 'cnae': '', 'descricao': 'Suporte técnico em informática'}})


class TestAprender(unittest.TestCase):
    EXPORT = """<ListaNotaFiscal>{}</ListaNotaFiscal>"""
    NFSE = ("<Nfse><InfNfse><Numero>{n}</Numero><Servico><ItemListaServico>{item}</ItemListaServico>"
            "<CodigoCnae>{cnae}</CodigoCnae><Discriminacao>Servico {n}</Discriminacao></Servico><PrestadorServico>"
            "<IdentificacaoPrestador><Cnpj>{prest}</Cnpj></IdentificacaoPrestador></PrestadorServico><TomadorServico>"
            "<IdentificacaoTomador><CpfCnpj><Cnpj>{tom}</Cnpj></CpfCnpj><InscricaoMunicipal>{im}</InscricaoMunicipal>"
            "</IdentificacaoTomador></TomadorServico></InfNfse></Nfse>")

    def test_aprende_tabela_e_inscricoes_e_a_tabela_usa_o_item(self):
        notas = [self.NFSE.format(n=1, item='0107', cnae='620150100', prest=CNPJ_PREST, tom=suporte.CNPJ_A, im='123456'),
                 self.NFSE.format(n=2, item='0107', cnae='620150100', prest='22333444000181', tom=suporte.CNPJ_A, im='123456'),
                 self.NFSE.format(n=3, item='0107', cnae='631190000', prest='33444555000107', tom=suporte.CNPJ_B, im='999'),
                 self.NFSE.format(n=4, item='1701', cnae='731170000', prest=CNPJ_PREST, tom=suporte.CNPJ_B, im='999')]
        with tempfile.TemporaryDirectory() as tmp:
            arq = Path(tmp) / 'exportacao_nota (1).xml'
            arq.write_text(self.EXPORT.format(''.join(notas)), 'utf-8')
            (Path(tmp) / 'ruim.xml').write_text('<quebrado', 'utf-8')
            tabela, inscricoes, avisos = campinas.aprender_de_exportacoes([arq, Path(tmp) / 'ruim.xml'])
        self.assertEqual(inscricoes, {suporte.CNPJ_A: '123456', suporte.CNPJ_B: '999'})
        self.assertEqual(tabela['item:0107']['cnae'], '620150100')                # mais usado (2 de 3)
        self.assertEqual(tabela['item:0107|33444555000107']['cnae'], '631190000')
        self.assertTrue(any('ilegível' in a for a in avisos))
        tab = _Tabela(tabela)
        d = campinas.dados_da_nota(xml_nacional(ctrib='010701'))                   # cTribNac 010701 → item 0107
        self.assertEqual(tab.buscar(d)['codigo_servico'], '0107')


class TestIntegracao(unittest.TestCase):
    def test_executar_gera_o_arquivo_na_pasta_do_mes(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / 'estado').mkdir()
            (raiz / 'estado' / 'campinas_servicos.json').write_text(json.dumps(TABELA), 'utf-8')
            cfg = robo.Config(pasta_saida=raiz, pasta_estado=raiz / 'estado', pausa_entre_empresas=0)
            emp = suporte.empresa()                                              # sem IM no cadastro:
            (raiz / 'estado' / 'campinas_inscricoes.json').write_text(json.dumps({emp.cnpj: '987654'}), 'utf-8')
            comp = robo.Competencia(2026, 10)
            n = nota(xml_nacional())
            n.competencia, n.emissao = comp, dt.date(2026, 10, 15)
            robo.executar(cfg, comp, [emp], robo.SenhaDoAmbiente(), {}, None, {}, extrator=lambda e: [n])
            arquivo = next(raiz.rglob('IMPORTA 10-2026.txt'))
            self.assertEqual(arquivo.parent.name, 'Importação Campinas')
            linhas = arquivo.read_bytes().decode(campinas.CODIFICACAO).split('\r\n')
            self.assertTrue(linhas[0].startswith('H987654'))
            self.assertEqual([len(l) for l in linhas if l], [31, 2955])           # H + 1 registro T
            self.assertEqual(linhas[1][41:55], CNPJ_PREST)
            # execução seguinte sem nenhuma nota apta: o arquivo antigo não pode ficar
            n2 = nota(xml_nacional(cnpj='11111111111111'))
            n2.competencia, n2.emissao = comp, dt.date(2026, 10, 15)
            robo.executar(cfg, comp, [emp], robo.SenhaDoAmbiente(), {}, None, {}, extrator=lambda e: [n2])
            self.assertFalse(arquivo.exists())


if __name__ == '__main__':
    unittest.main()
