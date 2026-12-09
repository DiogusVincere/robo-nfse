# -*- coding: utf-8 -*-
"""Campinas — arquivo de importação de serviços tomados de prestadores de OUTROS municípios (NFS-e Campinas/IMA).

Em Campinas, todo serviço tomado de prestador de fora tem de ser declarado ("NFSe Tomador"). O sistema da
prefeitura (IMA, desde 03/2025) aceita a declaração em lote por ARQUIVO, em NFSe Tomador > Importação Nota Tomador.
Este módulo gera esse arquivo no layout oficial ("Layout de importação de Serviços Tomados", IMA, 16 págs.):

  • texto de largura fixa; 1º registro "H" (único): a inscrição municipal do tomador declarante;
  • um registro "T" por nota, 2.955 posições, 55 campos (posições inicial/final do manual — tabela CAMPOS abaixo).

Antes de pôr uma nota no arquivo, o robô confere as regras do manual que dá para conferir sem o portal (CPF/CNPJ,
datas, alíquota entre 2% e 5%, base ≤ valor, retenções + ISS ≤ valor, duplicidade nota/prestador/serviço…). A nota
que não passa NÃO entra no arquivo: vira pendência, com o motivo, para o fiscal resolver. Nada é enviado ao portal: a
pessoa importa o arquivo, confere o retorno ("Gravado com sucesso" / "Consistido com ocorrência") e emite a guia.

O que o XML da NFS-e não traz e Campinas exige: o CÓDIGO DO SERVIÇO (5) e o CNAE (9) no cadastro de Campinas. Eles
vêm de uma tabela de equivalência (JSON) que o escritório preenche uma vez — o robô lista o que falta nela."""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import re
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

from lxml import etree

IBGE_CAMPINAS = '3509502'
TAMANHO_T = 2955
CODIFICACAO = 'cp1252'                       # sistema Windows/Java da IMA; acentos preservados (CONFERIR na 1ª importação)

# (nº, nome, tipo, posição inicial, posição final) — exatamente as do manual
CAMPOS = [
    (1, 'registro', 'A', 1, 1), (2, 'data_emissao', 'D', 2, 11), (3, 'competencia', 'D', 12, 18),
    (4, 'numero', 'N', 19, 33), (5, 'serie', 'A', 34, 38), (6, 'modelo', 'A', 39, 40),
    (7, 'tipo_prestador', 'N', 41, 41), (8, 'cpf_cnpj', 'N', 42, 55), (9, 'doc_exterior', 'N', 56, 75),
    (10, 'razao', 'A', 76, 225), (11, 'municipio_prestador', 'A', 226, 232), (12, 'simples', 'A', 233, 233),
    (13, 'mei', 'A', 234, 234), (14, 'estabelecido', 'A', 235, 235), (15, 'cep', 'N', 236, 243),
    (16, 'tipo_logradouro', 'A', 244, 268), (17, 'logradouro', 'A', 269, 318), (18, 'numero_end', 'N', 319, 328),
    (19, 'complemento', 'A', 329, 388), (20, 'bairro', 'A', 389, 448), (21, 'uf', 'A', 449, 450),
    (22, 'pais', 'N', 451, 454), (23, 'cidade', 'A', 455, 504), (24, 'codigo_servico', 'N', 505, 509),
    (25, 'cnae', 'N', 510, 518), (26, 'obra', 'N', 519, 533), (27, 'local_prestacao', 'A', 534, 536),
    (28, 'municipio_prestacao', 'A', 537, 543), (29, 'uf_prestacao', 'A', 544, 545),
    (30, 'municipio_exterior', 'A', 546, 595), (31, 'estado_exterior', 'A', 596, 645),
    (32, 'pais_prestacao', 'N', 646, 649), (33, 'local_resultado', 'A', 650, 652),
    (34, 'municipio_resultado', 'A', 653, 659), (35, 'uf_resultado', 'A', 660, 661),
    (36, 'municipio_exterior_resultado', 'A', 662, 711), (37, 'estado_exterior_resultado', 'A', 712, 761),
    (38, 'pais_resultado', 'N', 762, 765), (39, 'motivo_nao_retencao', 'A', 766, 766),
    (40, 'exigibilidade', 'N', 767, 767), (41, 'tipo_recolhimento', 'N', 768, 770), (42, 'aliquota', 'N', 771, 775),
    (43, 'valor_servico', 'N', 776, 790), (44, 'deducoes', 'N', 791, 805), (45, 'desconto_incond', 'N', 806, 820),
    (46, 'desconto_cond', 'N', 821, 835), (47, 'base_calculo', 'N', 836, 850), (48, 'pis', 'N', 851, 865),
    (49, 'cofins', 'N', 866, 880), (50, 'inss', 'N', 881, 895), (51, 'ir', 'N', 896, 910), (52, 'csll', 'N', 911, 925),
    (53, 'outras', 'N', 926, 940), (54, 'iss', 'N', 941, 955), (55, 'discriminacao', 'A', 956, 2955),
]
VALORES = {'deducoes', 'desconto_incond', 'desconto_cond', 'base_calculo', 'pis', 'cofins', 'inss', 'ir', 'csll',
           'outras', 'iss', 'valor_servico'}

UF_POR_CODIGO = {'11': 'RO', '12': 'AC', '13': 'AM', '14': 'RR', '15': 'PA', '16': 'AP', '17': 'TO', '21': 'MA',
                 '22': 'PI', '23': 'CE', '24': 'RN', '25': 'PB', '26': 'PE', '27': 'AL', '28': 'SE', '29': 'BA',
                 '31': 'MG', '32': 'ES', '33': 'RJ', '35': 'SP', '41': 'PR', '42': 'SC', '43': 'RS', '50': 'MS',
                 '51': 'MT', '52': 'GO', '53': 'DF'}
# tipos de logradouro: o que vem escrito na nota → o tipo do cadastro de Campinas (erro 24 se não existir lá)
TIPOS_LOGRADOURO = {'R': 'RUA', 'RUA': 'RUA', 'AV': 'AVENIDA', 'AVENIDA': 'AVENIDA', 'AL': 'ALAMEDA',
                    'ALAMEDA': 'ALAMEDA', 'EST': 'ESTRADA', 'ESTR': 'ESTRADA', 'ESTRADA': 'ESTRADA', 'ROD': 'RODOVIA',
                    'RODOVIA': 'RODOVIA', 'PC': 'PRACA', 'PCA': 'PRACA', 'PRACA': 'PRACA', 'TV': 'TRAVESSA',
                    'AVEN': 'AVENIDA', 'AVE': 'AVENIDA', 'TRAV': 'TRAVESSA', 'TRAVESSA': 'TRAVESSA', 'VIA': 'VIA', 'LG': 'LARGO', 'LARGO': 'LARGO',
                    'VL': 'VIELA', 'VIELA': 'VIELA', 'PQ': 'PARQUE', 'PARQUE': 'PARQUE', 'VD': 'VIADUTO',
                    'VIADUTO': 'VIADUTO', 'ESTRADA': 'ESTRADA', 'AC': 'ACESSO', 'ACESSO': 'ACESSO'}


def _municipios() -> dict:
    arq = Path(__file__).parent / 'interface' / 'web' / 'municipios.json'
    return {c: (nome, uf) for c, nome, uf in json.loads(arq.read_text('utf-8'))}


MUNICIPIOS = _municipios()


# --- formatação dos campos --------------------------------------------------------------------------------------------
def _sem_acento_de_controle(t: str) -> str:
    """Tira quebras de linha e caracteres que a codificação do arquivo não aceita (troca por sem acento)."""
    t = re.sub(r'[\r\n\t]+', ' ', t or '')
    try:
        t.encode(CODIFICACAO)
        return t
    except UnicodeEncodeError:
        return ''.join(c if c.encode(CODIFICACAO, 'ignore') else
                       unicodedata.normalize('NFKD', c).encode('ascii', 'ignore').decode() for c in t)


def alfa(v, tam: int) -> str:
    return _sem_acento_de_controle(str(v or '')).strip()[:tam].ljust(tam)


def num_esquerda(v, tam: int) -> str:
    """Numérico "alinhado à esquerda, restante com espaços" (é o que o manual pede)."""
    return re.sub(r'\D', '', str(v or ''))[:tam].ljust(tam)


def valor(v: Decimal, tam: int = 15) -> str:
    """999999999999.99 alinhado à esquerda com espaços; zero = campo preenchido com zeros."""
    v = (v or Decimal('0')).quantize(Decimal('0.01'), ROUND_HALF_UP)
    return '0' * tam if v == 0 else f'{v:.2f}'.ljust(tam)


def aliquota(v: Optional[Decimal]) -> str:
    """99.99 (ex.: 2.00); vazio = zeros, como o manual pede quando não se informa."""
    if not v:
        return '0' * 5
    return f'{v.quantize(Decimal("0.01"), ROUND_HALF_UP):.2f}'.ljust(5)


def montar_registro(campos: dict) -> str:
    """Monta o registro T pelas posições do manual; confere que cada campo cabe na sua faixa."""
    linha = [' '] * TAMANHO_T
    for n, nome, tipo, pi, pf in CAMPOS:
        tam = pf - pi + 1
        texto = campos.get(nome, '')
        if len(texto) != tam:
            raise ValueError(f'campo {n:02d} {nome}: {len(texto)} posições, o manual pede {tam}')
        linha[pi - 1:pf] = list(texto)
    return ''.join(linha)


def cabecalho(inscricao_municipal: str) -> str:
    return 'H' + alfa(inscricao_municipal, 30)


# --- leitura do que a nota traz ---------------------------------------------------------------------------------------
def _l(e):
    return etree.QName(e).localname if isinstance(e.tag, str) else ''


def _g(el, *nomes):
    if el is None:
        return None
    return next((e for e in el.iter() if _l(e) in nomes), None)


def _t(el, nome) -> str:
    x = _g(el, nome)
    return (x.text or '').strip() if x is not None and x.text else ''


def _d(v) -> Decimal:
    try:
        return Decimal(str(v).replace(',', '.')) if v not in (None, '') else Decimal('0')
    except InvalidOperation:
        return Decimal('0')


def _data(v: str) -> Optional[dt.date]:
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', v or '')
    return dt.date(*map(int, m.groups())) if m else None


@dataclasses.dataclass
class DadosNota:
    """O que interessa a Campinas, já tirado do XML (layout Nacional ou Nota Paulistana)."""
    numero: str
    serie: str
    emissao: Optional[dt.date]
    competencia: Optional[dt.date]
    cpf_cnpj: str
    razao: str
    municipio: str
    cep: str
    tipo_logradouro: str
    logradouro: str
    numero_end: str
    complemento: str
    bairro: str
    uf: str
    simples: str                                        # S/N
    mei: str                                            # S/N
    servico_nota: str                                   # código do serviço como veio na nota (cTribNac ou SP)
    descricao_servico: str
    local_prestacao: str                                # IBGE
    valor_servico: Decimal
    deducoes: Decimal
    desconto_incond: Decimal
    desconto_cond: Decimal
    base: Decimal
    aliquota: Decimal
    iss: Decimal
    retido: bool                                        # retido pelo TOMADOR (tpRetISSQN 2 / ISSRetido)
    imune_isento: str                                   # '' ou o motivo (imunidade/isenção/exportação…)
    discriminacao: str
    retido_intermediario: bool = False                  # tpRetISSQN 3: quem reteve foi o intermediário
    avisos: list = dataclasses.field(default_factory=list)


def _separar_logradouro(texto: str) -> tuple[str, str]:
    """'R. JOSE BONIFACIO' → ('RUA', 'JOSE BONIFACIO'). Tipo não reconhecido → ('', texto)."""
    t = (texto or '').strip()
    m = re.match(r'^([A-Za-zÀ-ú]+)\.?\s+(.*)$', t)
    if m:
        tipo = TIPOS_LOGRADOURO.get(unicodedata.normalize('NFKD', m.group(1)).encode('ascii', 'ignore').decode().upper())
        if tipo:
            return tipo, m.group(2)
    return '', t


def gravar_atomico(destino: Path, dados: bytes) -> None:
    """Grava num .tmp ao lado e troca de uma vez: queda no meio não deixa arquivo pela metade."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + '.tmp')
    tmp.write_bytes(dados)
    tmp.replace(destino)


class TiposPorCep:
    """Quando a nota traz só o nome da rua ("BRIG FARIA LIMA"), o tipo do logradouro sai do CEP: consulta pública
    ao ViaCEP (base dos Correios), uma vez por CEP, com cache em JSON. Só o CEP sai da máquina — é o endereço
    comercial do prestador, que já está na nota. Sem rede ou sem resposta, a nota fica pendente, como antes."""
    URL = 'https://viacep.com.br/ws/{}/json/'

    def __init__(self, cache: Optional[Path], consultar=None):
        self.cache = cache
        try:
            self.dados = json.loads(cache.read_text('utf-8')) if cache and cache.exists() else {}
        except (OSError, ValueError):                      # cache corrompido: começa de novo, não derruba o robô
            self.dados = {}
        self.consultar = consultar or self._viacep

    def _viacep(self, cep: str) -> str:
        import urllib.request
        with urllib.request.urlopen(self.URL.format(cep), timeout=10) as r:     # noqa: S310 (URL fixa, https)
            return json.loads(r.read().decode('utf-8')).get('logradouro', '')

    def tipo(self, cep: str) -> str:
        cep = re.sub(r'\D', '', cep or '')
        if len(cep) != 8:
            return ''
        if cep in self.dados:
            return self.dados[cep]
        try:
            tipo = _separar_logradouro(self.consultar(cep))[0]
        except Exception:
            return ''                                      # sem rede: tenta de novo na próxima execução
        if not tipo:
            return ''                                      # resposta sem tipo reconhecível: não fica no cache
        self.dados[cep] = tipo
        if self.cache:
            try:                                           # cache é conveniência: falha ao gravar não para nada
                gravar_atomico(self.cache, json.dumps(self.dados, ensure_ascii=False, indent=1,
                                                      sort_keys=True).encode('utf-8'))
            except OSError:
                pass
        return tipo


def dados_da_nota(xml: str) -> DadosNota:
    raiz = etree.fromstring(xml.encode('utf-8'), etree.XMLParser(resolve_entities=False, no_network=True))
    if _g(raiz, 'infNFSe') is not None or _g(raiz, 'infDPS') is not None:
        return _nacional(raiz)
    return _sao_paulo(raiz)


def _nacional(raiz) -> DadosNota:
    inf, dps = _g(raiz, 'infNFSe'), _g(raiz, 'infDPS')
    # tpEmit 1: o prestador emitiu (infNFSe/emit é ele). 2/3: tomador ou intermediário emitiram — o prestador está
    # em infDPS/prest, e infNFSe/emit é quem emitiu (não pode ir como prestador para Campinas)
    if (_t(dps, 'tpEmit') or '1') == '1':
        emit = _g(inf, 'emit') if inf is not None else None
        if emit is None:
            emit = _g(dps, 'prest')
    else:
        emit = _g(dps, 'prest')
    end = _g(emit, 'enderNac', 'end')
    tipo, lgr = _separar_logradouro(_t(end, 'xLgr'))
    regtrib = _g(dps, 'regTrib')
    op_sn = _t(regtrib, 'opSimpNac')                   # 1 não optante, 2 MEI, 3 ME/EPP
    trib_mun = _g(dps, 'tribMun')
    trib_issqn = _t(trib_mun, 'tribISSQN')             # 1 tributável, 2 imunidade, 3 exportação, 4 não incidência
    v_serv = _d(_t(_g(dps, 'vServPrest'), 'vServ'))
    desc_inc = _d(_t(dps, 'vDescIncond'))
    deducoes = _d(_t(_g(dps, 'vDedRed'), 'vDR'))
    base = _d(_t(inf, 'vBC')) if _t(inf, 'vBC') else v_serv - deducoes - desc_inc
    return DadosNota(
        numero=_t(inf, 'nNFSe'), serie=_t(dps, 'serie'),
        emissao=_data(_t(inf, 'dhProc') or _t(dps, 'dhEmi')), competencia=_data(_t(dps, 'dCompet')),
        cpf_cnpj=re.sub(r'\D', '', _t(emit, 'CNPJ') or _t(emit, 'CPF')), razao=_t(emit, 'xNome'),
        municipio=_t(end, 'cMun') or _t(inf, 'cLocEmi'), cep=_t(end, 'CEP'), tipo_logradouro=tipo, logradouro=lgr,
        numero_end=_t(end, 'nro'), complemento=_t(end, 'xCpl'), bairro=_t(end, 'xBairro'), uf=_t(end, 'UF'),
        simples='S' if op_sn == '3' else 'N', mei='S' if op_sn == '2' else 'N',
        servico_nota=_t(dps, 'cTribNac'), descricao_servico=_t(dps, 'xDescServ'),
        local_prestacao=_t(dps, 'cLocPrestacao'), valor_servico=v_serv, deducoes=deducoes, desconto_incond=desc_inc,
        desconto_cond=_d(_t(dps, 'vDescCond')), base=base,
        aliquota=_d(_t(inf, 'pAliqAplic') or _t(trib_mun, 'pAliq')), iss=_d(_t(inf, 'vISSQN')),
        retido=_t(trib_mun, 'tpRetISSQN') == '2',
        retido_intermediario=_t(trib_mun, 'tpRetISSQN') == '3',
        imune_isento={'2': 'imunidade', '3': 'exportação', '4': 'não incidência'}.get(trib_issqn, ''),
        discriminacao=_t(dps, 'xDescServ'))


def _sao_paulo(raiz) -> DadosNota:
    end = _g(raiz, 'EnderecoPrestador')
    tipo_sp = _t(end, 'TipoLogradouro')
    tipo = TIPOS_LOGRADOURO.get(tipo_sp.upper().rstrip('.'), '')
    v_serv, ded = _d(_t(raiz, 'ValorServicos')), _d(_t(raiz, 'ValorDeducoes'))
    aliq = _d(_t(raiz, 'AliquotaServicos'))
    aliq = aliq * 100 if aliq and aliq < 1 else aliq       # SP manda 0.05 para 5%
    opcao = _t(raiz, 'OpcaoSimples')                       # 0 normal; 4 Simples Nacional (SP), 5 MEI (conferir)
    return DadosNota(
        numero=_t(raiz, 'NumeroNFe'), serie='', emissao=_data(_t(raiz, 'DataEmissaoNFe')),
        competencia=_data(_t(raiz, 'DataFatoGeradorNFe') or _t(raiz, 'DataEmissaoNFe')),
        cpf_cnpj=re.sub(r'\D', '', _t(_g(raiz, 'CPFCNPJPrestador'), 'CNPJ') or _t(_g(raiz, 'CPFCNPJPrestador'), 'CPF')),
        razao=_t(raiz, 'RazaoSocialPrestador'), municipio=_t(end, 'Cidade') or '3550308', cep=_t(end, 'CEP'),
        tipo_logradouro=tipo, logradouro=_t(end, 'Logradouro'), numero_end=_t(end, 'NumeroEndereco'),
        complemento=_t(end, 'ComplementoEndereco'), bairro=_t(end, 'Bairro'), uf=_t(end, 'UF') or 'SP',
        simples='S' if opcao == '4' else 'N', mei='S' if opcao == '5' else 'N',
        servico_nota='SP' + _t(raiz, 'CodigoServico'), descricao_servico='',
        local_prestacao=_t(raiz, 'MunicipioPrestacao') or _t(end, 'Cidade') or '3550308',
        valor_servico=v_serv, deducoes=ded,
        desconto_incond=Decimal('0'), desconto_cond=Decimal('0'), base=v_serv - ded, aliquota=aliq,
        iss=_d(_t(raiz, 'ValorISS')), retido=(_t(raiz, 'ISSRetido') or '').lower() == 'true', imune_isento='',
        discriminacao=_t(raiz, 'Discriminacao'),
        avisos=[] if _t(raiz, 'MunicipioPrestacao') else
        ['local da prestação não veio na nota: assumido o município do prestador — conferir'])


# --- tabela de equivalência de serviço (código e CNAE de Campinas) ---------------------------------------------------
class TabelaServicos:
    """Chaves, da mais específica para a mais geral: "<cTribNac>|<CNPJ do prestador>", "<cTribNac>",
    "item:<item LC 116 (4 primeiros dígitos do cTribNac)>|<CNPJ>" e "item:<item LC 116>" — as duas últimas são as que
    `aprender_de_exportacoes` monta a partir das declarações que o escritório já fez no portal.

    JSON {"<código da nota>": {"codigo_servico": "01234", "cnae": "620150100", "descricao": "…"}}.
    O código da nota é o cTribNac (Nacional, 6 dígitos) ou "SP" + CodigoServico (Nota Paulistana). Pode haver
    exceção por prestador: chave "<código>|<CNPJ do prestador>" vale mais que a geral."""

    def __init__(self, arquivo: Optional[Path]):
        self.arquivo = arquivo
        self.dados = json.loads(arquivo.read_text('utf-8')) if arquivo and arquivo.exists() else {}
        self.faltando: dict[str, str] = {}

    def buscar(self, d: DadosNota) -> Optional[dict]:
        lc = 'item:' + d.servico_nota[:4] if re.fullmatch(r'\d{6}', d.servico_nota or '') else ''
        item = (self.dados.get(f'{d.servico_nota}|{d.cpf_cnpj}') or self.dados.get(d.servico_nota)
                or (lc and (self.dados.get(f'{lc}|{d.cpf_cnpj}') or self.dados.get(lc))))
        valido = (item and re.fullmatch(r'\d{1,5}', str(item.get('codigo_servico', '')).strip())
                  and re.fullmatch(r'\d{9}', str(item.get('cnae', '')).strip()))
        if not valido:
            self.faltando[d.servico_nota] = d.descricao_servico or d.discriminacao[:80]
            return None
        return item

    def gravar_modelo_do_que_falta(self, destino: Path) -> Optional[Path]:
        """Gera um JSON com as chaves que faltam (para o escritório preencher e juntar à tabela)."""
        existente = {}
        if destino.exists():
            try:
                existente = json.loads(destino.read_text('utf-8'))
            except ValueError:
                existente = {}
        # o que já está na tabela sai; o que o escritório já preencheu no modelo fica; o que falta agora entra
        modelo = {k: v for k, v in existente.items() if k not in self.dados}
        for k, desc in self.faltando.items():
            modelo.setdefault(k, {'codigo_servico': '', 'cnae': '', 'descricao': desc})
        if not modelo:
            return None
        gravar_atomico(destino, json.dumps(dict(sorted(modelo.items())), ensure_ascii=False, indent=1).encode('utf-8'))
        return destino


# --- validação (as regras do manual que dá para conferir sem o portal) e o registro T --------------------------------
def cpf_cnpj_valido(doc: str) -> bool:
    d = [int(c) for c in doc]
    if len(d) == 14:
        pesos = ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
        for tam, p in zip((12, 13), pesos):
            r = sum(x * y for x, y in zip(d[:tam], p)) % 11
            if d[tam] != (0 if r < 2 else 11 - r):
                return False
        return len(set(d)) > 1
    if len(d) == 11:
        for tam in (9, 10):
            r = sum(x * y for x, y in zip(d[:tam], range(tam + 1, 1, -1))) * 10 % 11
            if d[tam] != (0 if r == 10 else r):
                return False
        return len(set(d)) > 1
    return False


def registro_t(d: DadosNota, servico: dict, cnpj_tomador: str, hoje: dt.date) -> tuple[Optional[str], list[str]]:
    """(linha T, []) ou (None, [motivos]). Os números entre parênteses são os erros do manual que a regra evita."""
    p = []
    if not d.cpf_cnpj or not cpf_cnpj_valido(d.cpf_cnpj):
        p.append('CPF/CNPJ do prestador ausente ou inválido (15/16)')
    if d.cpf_cnpj == cnpj_tomador:
        p.append('prestador é o próprio tomador (2)')
    if not d.emissao:
        p.append('sem data de emissão (3)')
    elif (d.emissao.year, d.emissao.month) > (hoje.year, hoje.month):
        p.append('emissão depois do mês atual (4)')
    if not d.competencia:
        p.append('sem competência (7)')
    elif d.emissao and (d.competencia.year, d.competencia.month) > (d.emissao.year, d.emissao.month):
        p.append('competência maior que a emissão (6)')
    if not d.numero:
        p.append('sem número da nota (8)')
    if not d.razao:
        p.append('sem razão social do prestador (17)')
    if d.municipio not in MUNICIPIOS:
        p.append(f'município do prestador {d.municipio!r} não encontrado (13/75)')
    elif d.municipio == IBGE_CAMPINAS:
        p.append('prestador de Campinas: não é "outro município" (27)')
    if not re.fullmatch(r'\d{8}', d.cep or ''):
        p.append('CEP do prestador ausente (15/78)')
    if not d.tipo_logradouro:
        p.append('tipo de logradouro do prestador não identificado (24) — conferir o endereço')
    if d.simples == 'S' and d.mei == 'S':
        p.append('Simples e MEI ao mesmo tempo (20)')
    if d.local_prestacao and d.local_prestacao not in MUNICIPIOS:
        p.append(f'município da prestação {d.local_prestacao!r} não encontrado (43)')
    if d.valor_servico <= 0:
        p.append('valor do serviço zerado (29)')
    if d.base > d.valor_servico:
        p.append('base de cálculo maior que o valor (64)')
    if d.deducoes + d.desconto_incond > d.valor_servico:
        p.append('deduções + desconto maior que o valor (61)')
    # exigibilidade, recolhimento e alíquota (regras 65, 66, 71, 72)
    if d.imune_isento in ('imunidade', 'exportação'):
        exig, recol, aliq, iss = ('5' if d.imune_isento == 'imunidade' else '4'), 'NAP', None, Decimal('0')
    elif d.imune_isento == 'não incidência':
        exig, recol, aliq, iss = '2', 'RNF' if d.retido else 'RPP', d.aliquota, d.iss
    else:
        exig, recol = '1', ('RNF' if d.retido else 'RPP')
        informa_aliquota = recol == 'RPP' or d.simples == 'S' or d.mei == 'S'
        aliq = d.aliquota if informa_aliquota else None
        iss = d.iss
        if informa_aliquota and not (Decimal('2') <= (d.aliquota or 0) <= Decimal('5')):
            p.append(f'alíquota {d.aliquota}% fora do intervalo de 2% a 5% (72)')
        if exig == '1' and iss <= 0 and recol == 'RPP':
            p.append('ISS da nota zerado com recolhimento pelo prestador (54) — conferir')
    if d.retido_intermediario:
        p.append('ISS retido pelo INTERMEDIÁRIO (tpRetISSQN 3): não é retenção do tomador — declarar à mão')
    if not servico:
        p.append(f'código do serviço/CNAE de Campinas não cadastrado (ou inválido) na tabela para '
                 f'"{d.servico_nota}" (36/38/40)')
    if p:
        return None, p
    uf_prest = UF_POR_CODIGO.get((d.local_prestacao or d.municipio)[:2], '')
    campos = {
        'registro': 'T', 'data_emissao': d.emissao.strftime('%d/%m/%Y'), 'competencia': d.competencia.strftime('%m/%Y'),
        'numero': num_esquerda(d.numero, 15), 'serie': alfa(d.serie, 5), 'modelo': alfa('OM' if len(d.cpf_cnpj) == 14 else 'R', 2),
        'tipo_prestador': '1', 'cpf_cnpj': num_esquerda(d.cpf_cnpj, 14), 'doc_exterior': ' ' * 20,
        'razao': alfa(d.razao, 150), 'municipio_prestador': alfa(d.municipio, 7), 'simples': d.simples,
        'mei': d.mei, 'estabelecido': 'N', 'cep': num_esquerda(d.cep, 8), 'tipo_logradouro': alfa(d.tipo_logradouro, 25),
        'logradouro': alfa(d.logradouro, 50), 'numero_end': num_esquerda(d.numero_end, 10),
        'complemento': ' ' * 60, 'bairro': alfa(d.bairro, 60), 'uf': alfa(d.uf, 2), 'pais': ' ' * 4,
        'cidade': alfa(MUNICIPIOS[d.municipio][0], 50), 'codigo_servico': num_esquerda(servico['codigo_servico'], 5),
        'cnae': num_esquerda(servico['cnae'], 9), 'obra': ' ' * 15, 'local_prestacao': 'LOC',
        'municipio_prestacao': alfa(d.local_prestacao or d.municipio, 7), 'uf_prestacao': alfa(uf_prest, 2),
        'municipio_exterior': ' ' * 50, 'estado_exterior': ' ' * 50, 'pais_prestacao': ' ' * 4,
        'local_resultado': ' ' * 3, 'municipio_resultado': ' ' * 7, 'uf_resultado': ' ' * 2,
        'municipio_exterior_resultado': ' ' * 50, 'estado_exterior_resultado': ' ' * 50, 'pais_resultado': ' ' * 4,
        'motivo_nao_retencao': ' ', 'exigibilidade': exig, 'tipo_recolhimento': recol, 'aliquota': aliquota(aliq),
        'valor_servico': valor(d.valor_servico), 'deducoes': valor(d.deducoes), 'desconto_incond': valor(d.desconto_incond),
        'desconto_cond': valor(d.desconto_cond), 'base_calculo': valor(d.base), 'iss': valor(iss),
        'discriminacao': alfa(d.discriminacao, 2000),
    }
    return campos, []


def completar_retencoes(campos: dict, ret) -> list[str]:
    """Retenções federais da nota (Retencoes do robô) nos campos 48–53. A soma PIS+COFINS+CSLL sem separação
    (NT 007 / SP desde 05/2026) vai em "outras retenções" (53) — e vira aviso para o fiscal conferir."""
    avisos = []
    campos.update({'pis': valor(Decimal(str(ret.pis))), 'cofins': valor(Decimal(str(ret.cofins))),
                   'inss': valor(Decimal(str(ret.inss))), 'ir': valor(Decimal(str(ret.irrf))),
                   'csll': valor(Decimal(str(ret.csll))), 'outras': valor(Decimal(str(ret.csrf)))})
    if ret.csrf:
        avisos.append(f'CSRF ({ret.csrf_quais}) somada na nota: lançada em "outras retenções" — conferir')
    return avisos


@dataclasses.dataclass
class Arquivo:
    texto: str                                          # conteúdo (CRLF), pronto para gravar em CODIFICACAO
    incluidas: list                                     # [(Nota, avisos)]
    pendentes: list                                     # [(Nota, motivos)]


def gerar_arquivo(notas: list, inscricao_municipal: str, cnpj_tomador: str, tabela: TabelaServicos,
                  hoje: Optional[dt.date] = None, ceps: Optional[TiposPorCep] = None) -> Arquivo:
    """Um arquivo por empresa e competência: H + um T por nota que passou nas regras."""
    hoje = hoje or dt.date.today()
    linhas, incluidas, pendentes, vistas = [cabecalho(inscricao_municipal)], [], [], set()
    if not re.sub(r'\s', '', inscricao_municipal or ''):
        return Arquivo('', [], [(n, ['inscrição municipal do tomador não cadastrada (registro H)']) for n in notas])
    for n in notas:
        try:
            d = dados_da_nota(n.xml)
        except Exception as e:                                           # XML que não é NFS-e lida pelo robô
            pendentes.append((n, [f'XML ilegível para Campinas: {e}']))
            continue
        if not d.tipo_logradouro and ceps is not None:
            d.tipo_logradouro = ceps.tipo(d.cep)
        campos, motivos = registro_t(d, tabela.buscar(d), cnpj_tomador, hoje)
        if campos is None:
            pendentes.append((n, motivos))
            continue
        avisos = list(d.avisos) + completar_retencoes(campos, n.retencoes)
        soma = sum(Decimal(campos[k].strip() or '0') for k in ('desconto_incond', 'desconto_cond', 'pis', 'cofins',
                                                                'inss', 'ir', 'csll', 'outras'))
        if campos['tipo_recolhimento'] == 'RNF':
            soma += Decimal(campos['iss'].strip() or '0')
        if soma > d.valor_servico:
            pendentes.append((n, ['descontos + retenções + ISS retido maior que o valor da nota (62)']))
            continue
        chave = (d.numero.lstrip('0'), d.cpf_cnpj, campos['codigo_servico'])
        if chave in vistas:
            pendentes.append((n, ['nota repetida no arquivo (74)']))
            continue
        vistas.add(chave)
        linhas.append(montar_registro(campos))
        incluidas.append((n, avisos))
    texto = '\r\n'.join(linhas) + '\r\n' if incluidas else ''
    return Arquivo(texto, incluidas, pendentes)


# --- Aprender com o que o escritório já declarou no portal --------------------------------------------------------------
def aprender_de_exportacoes(arquivos) -> tuple[dict, dict, list]:
    """Lê os "exportacao_nota*.xml" exportados do portal de Campinas (NFS-e Tomador já declaradas pela equipe) e
    devolve (tabela, inscricoes, avisos):
      tabela      {"item:<LC>|<CNPJ prestador>": {...}, "item:<LC>": {...}} com codigo_servico (ItemListaServico) e
                  cnae (CodigoCnae). Na chave geral vale o CNAE mais usado; empate ou divergência vira aviso;
      inscricoes  {CNPJ do tomador: inscrição municipal} (o registro H).
    Só leitura dos arquivos."""
    import collections
    por_prestador = collections.defaultdict(collections.Counter)
    por_item, inscricoes, avisos, descricao = collections.defaultdict(collections.Counter), {}, [], {}
    for arq in arquivos:
        try:
            raiz = etree.parse(str(arq), etree.XMLParser(resolve_entities=False, no_network=True)).getroot()
        except (OSError, etree.XMLSyntaxError) as e:
            avisos.append(f'{Path(arq).name}: XML ilegível ({e})')
            continue
        for nfse in (e for e in raiz.iter() if _l(e) == 'InfNfse'):
            serv = _g(nfse, 'Servico')
            item = re.sub(r'\D', '', _t(serv, 'ItemListaServico'))
            cnae = re.sub(r'\D', '', _t(serv, 'CodigoCnae'))
            prest = re.sub(r'\D', '', _t(_g(nfse, 'IdentificacaoPrestador'), 'Cnpj')
                           or _t(_g(nfse, 'IdentificacaoPrestador'), 'Cpf'))
            ident_tom = _g(nfse, 'IdentificacaoTomador')
            tom = re.sub(r'\D', '', _t(ident_tom, 'Cnpj') or _t(ident_tom, 'Cpf'))
            im = re.sub(r'\D', '', _t(ident_tom, 'InscricaoMunicipal'))
            if tom and im:
                inscricoes[tom] = im
            if not (re.fullmatch(r'\d{3,4}', item) and re.fullmatch(r'\d{9}', cnae)):
                continue
            item = item.zfill(4)
            if prest:
                por_prestador[f'item:{item}|{prest}'][cnae] += 1
                descricao.setdefault(f'item:{item}|{prest}', _t(serv, 'Discriminacao')[:80])
            por_item[item][cnae] += 1
    tabela = {}
    for chave, cnaes in por_prestador.items():
        (cnae, n), *resto = cnaes.most_common()
        if resto:                                      # o mesmo prestador/serviço declarado com CNAEs diferentes
            avisos.append(f'{chave}: CNAEs diferentes nas declarações {dict(cnaes)} — vale o mais usado ({cnae})')
        tabela[chave] = {'codigo_servico': chave.split('|')[0][5:], 'cnae': cnae, 'descricao': descricao[chave],
                         'origem': f'aprendido das declarações no portal ({n} de {sum(cnaes.values())})'}
    for item, cnaes in por_item.items():
        (cnae, n), *resto = cnaes.most_common()
        if resto and resto[0][1] == n:
            avisos.append(f'item:{item}: CNAEs empatados {dict(cnaes)} — só vale por prestador')
            continue
        tabela[f'item:{item}'] = {'codigo_servico': item, 'cnae': cnae, 'origem': f'mais usado ({n} de {sum(cnaes.values())})'}
    return tabela, inscricoes, avisos
