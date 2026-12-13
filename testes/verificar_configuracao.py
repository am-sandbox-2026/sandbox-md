#!/usr/bin/env python3
"""
Verificador da configuração do GitHub Team (e do cofre no Google Cloud) para SaMD.

SÓ LÊ. Não altera nada no GitHub nem no Google Cloud.

Confere organização, times, permissões, rulesets, ambiente "producao", variáveis,
segredos (só os nomes), etiqueta, arquivos do kit, workflows, chaves de assinatura
e, se pedido, o bucket de evidências. Gera um relatório (Markdown + JSON) com
impressão digital SHA-256, para anexar ao relatório de validação da ferramenta.

Uso (rode como DONO da organização; alguns itens só donos conseguem ler):
    gh auth login                      # uma vez
    python3 testes/verificar_configuracao.py --repo ORG/REPO --modo sandbox
    python3 testes/verificar_configuracao.py --repo ORG/REPO --modo producao \
        --bucket empresa-evidencias-samd --retencao-minima 10y

Situações:  OK | FALHA | AVISO | NAO_VERIFICADO | INFO
Sai com código 1 se houver alguma FALHA.
Usa só a biblioteca padrão do Python (e o gcloud, se --bucket for usado).
"""
import argparse
import base64
import datetime as dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
ID_GITHUB_ACTIONS = 15368
TIMES = ("desenvolvimento", "qualidade", "liberacao")
CHECKS = ("testes", "mudanca-aprovada")
WORKFLOWS = (".github/workflows/ci.yml", ".github/workflows/liberacao.yml",
             ".github/workflows/retrato-diario.yml", ".github/workflows/revisao-acessos.yml")
ARQUIVOS = WORKFLOWS + (".github/scripts/evidencias.py", ".github/CODEOWNERS",
                        ".github/pull_request_template.md", ".github/ISSUE_TEMPLATE/config.yml",
                        ".github/ISSUE_TEMPLATE/solicitacao-de-mudanca.yml",
                        ".github/ISSUE_TEMPLATE/desligamento.yml")
VARIAVEIS = ("APROVADORES_MUDANCA", "APROVADORES_LIBERACAO", "GCS_BUCKET_EVIDENCIAS", "GCP_WIF_PROVIDER")
OK, FALHA, AVISO, NV, INFO = "OK", "FALHA", "AVISO", "NAO_VERIFICADO", "INFO"
ICONE = {OK: "✅", FALHA: "❌", AVISO: "⚠️", NV: "❔", INFO: "ℹ️"}


# ------------------------------------------------------------------ API (só GET)
class Api:
    def __init__(self, token):
        self.token = token

    def get(self, path, headers=None, **params):
        """Devolve (status_http, dados). Nunca lança exceção por erro HTTP."""
        url = path if path.startswith("http") else f"{API}{path}"
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        h = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
             "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "verificador-samd"}
        h.update(headers or {})
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                corpo = r.read()
                self._link = r.headers.get("Link", "") or ""
                return r.status, (json.loads(corpo) if corpo else None)
        except urllib.error.HTTPError as e:
            self._link = ""
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, None
        except Exception as e:  # noqa: BLE001  (rede, DNS, etc.)
            self._link = ""
            return 0, {"message": str(e)}

    def lista(self, path, key=None, **params):
        """Pagina. Devolve (lista, None) ou (None, 'motivo')."""
        params.setdefault("per_page", 100)
        itens, url, primeira = [], path, True
        while url:
            st, d = self.get(url, **(params if primeira else {}))
            primeira = False
            if st != 200:
                return None, motivo(st, d)
            itens += (d.get(key) or []) if key else (d or [])
            m = re.search(r'<([^>]+)>;\s*rel="next"', self._link)
            url = m.group(1) if m else None
        return itens, None


def motivo(st, d):
    msg = (d or {}).get("message", "") if isinstance(d, dict) else ""
    dica = {401: "token inválido", 403: "sem permissão (rode como dono)", 404: "não existe ou sem permissão"}
    return f"HTTP {st} {dica.get(st, '')} {msg}".strip()


# ------------------------------------------------------------------ resultados
class Relatorio:
    def __init__(self):
        self.itens = []

    def add(self, area, item, situacao, detalhe="", requisito=""):
        self.itens.append({"id": f"C{len(self.itens) + 1:02d}", "area": area, "item": item,
                           "situacao": situacao, "detalhe": detalhe, "requisito": requisito})
        print(f"{ICONE[situacao]} [{area}] {item}" + (f" — {detalhe}" if detalhe else ""))

    def total(self, s):
        return sum(1 for i in self.itens if i["situacao"] == s)


def nomes(lista_):
    return {(x or "").strip().lower() for x in (lista_ or "").split(",") if (x or "").strip()}


def cobre(cond, ref):
    inc = ((cond or {}).get("ref_name") or {}).get("include", [])
    exc = ((cond or {}).get("ref_name") or {}).get("exclude", [])
    casa = lambda pats: any(p == "~ALL" or fnmatch.fnmatchcase(ref, p) for p in pats)  # noqa: E731
    return casa(inc) and not casa(exc)


def descrever_bypass(b, ids_times):
    nome = ids_times.get(b.get("actor_id")) if b.get("actor_type") == "Team" else None
    return f"{b.get('actor_type')}:{nome or b.get('actor_id')}"


# ------------------------------------------------------------------ verificações
def organizacao(api, rel, org, ctx):
    A = "Organização"
    st, o = api.get(f"/orgs/{org}")
    if st != 200:
        rel.add(A, "Ler dados da organização", FALHA, motivo(st, o))
        return
    plano = (o.get("plan") or {}).get("name")
    if plano is None:
        rel.add(A, "Plano da organização", NV, "só donos veem o plano", "Decisão: GitHub Team")
    else:
        rel.add(A, "Plano da organização", OK if plano in ("team", "enterprise") else FALHA,
                plano, "Rulesets/ambientes em repositório privado exigem Team ou superior")
    tfa = o.get("two_factor_requirement_enabled")
    rel.add(A, "2FA obrigatório", NV if tfa is None else (OK if tfa else FALHA),
            "só donos veem" if tfa is None else str(tfa), "SOP Controle de acesso")
    perm = o.get("default_repository_permission")
    rel.add(A, "Permissão base dos membros = nenhuma", NV if perm is None else (OK if perm == "none" else FALHA),
            str(perm), "Acesso só pelos times")
    for campo, desc in (("members_can_fork_private_repositories", "Membros podem fazer fork de repositório privado"),
                        ("members_can_create_public_repositories", "Membros podem criar repositório público")):
        if o.get(campo) is not None:
            rel.add(A, desc, AVISO if o[campo] else OK, str(o[campo]), "Evitar cópia do código fora do controle")

    donos, e = api.lista(f"/orgs/{org}/members", role="admin")
    if donos is None:
        rel.add(A, "Donos da organização (máx. 2)", NV, e)
    else:
        ctx["donos"] = sorted(u["login"] for u in donos)
        rel.add(A, "Donos da organização (máx. 2)", OK if len(donos) <= 2 else AVISO,
                ", ".join(ctx["donos"]), "SOP Controle de acesso")
    sem2fa, e = api.lista(f"/orgs/{org}/members", filter="2fa_disabled")
    rel.add(A, "Membros sem 2FA", NV if sem2fa is None else (OK if not sem2fa else FALHA),
            e or (", ".join(u["login"] for u in sem2fa) or "nenhum"), "SOP Controle de acesso")

    st, w = api.get(f"/orgs/{org}/actions/permissions/workflow")
    if st == 200:
        rel.add(A, "Actions não pode aprovar PRs (organização)",
                FALHA if w.get("can_approve_pull_request_reviews") else OK,
                f"can_approve_pull_request_reviews={w.get('can_approve_pull_request_reviews')}",
                "Aprovação tem que ser de uma pessoa")
        rel.add(A, "Permissão padrão do GITHUB_TOKEN = leitura (organização)",
                OK if w.get("default_workflow_permissions") == "read" else AVISO, w.get("default_workflow_permissions"))
    else:
        rel.add(A, "Permissões do Actions (organização)", NV, motivo(st, w))


def times(api, rel, org, owner, repo, ctx):
    A = "Times"
    for slug in TIMES:
        st, t = api.get(f"/orgs/{org}/teams/{slug}")
        if st != 200:
            rel.add(A, f"Time '{slug}' existe", FALHA, motivo(st, t))
            continue
        ctx["ids_times"][t["id"]] = slug
        rel.add(A, f"Time '{slug}' visível", OK if t.get("privacy") == "closed" else FALHA,
                f"privacy={t.get('privacy')}", "Time secreto não vale como CODEOWNER")
        ms, e = api.lista(f"/orgs/{org}/teams/{slug}/members")
        ctx["membros"][slug] = {m["login"].lower() for m in ms} if ms is not None else None
        rel.add(A, f"Membros de '{slug}'", INFO if ms is not None else NV,
                e or (", ".join(sorted(ctx["membros"][slug])) or "(vazio)"))
        st, r = api.get(f"/orgs/{org}/teams/{slug}/repos/{owner}/{repo}",
                        headers={"Accept": "application/vnd.github.v3.repository+json"})
        if st == 404:
            rel.add(A, f"'{slug}' tem Write no repositório", FALHA, "time sem acesso ao repositório",
                    "CODEOWNERS exige time com Write; liberação exige Write")
        elif st != 200:
            rel.add(A, f"'{slug}' tem Write no repositório", NV, motivo(st, r))
        else:
            p = r.get("permissions") or {}
            sit = AVISO if p.get("admin") else (OK if p.get("push") else FALHA)
            rel.add(A, f"'{slug}' tem Write no repositório", sit,
                    "admin (excessivo)" if p.get("admin") else ("write" if p.get("push") else "sem write"),
                    "CODEOWNERS exige time com Write; liberação exige Write")


def repositorio(api, rel, r, ctx):
    A = "Repositório"
    st, d = api.get(f"/repos/{r}")
    if st != 200:
        rel.add(A, "Ler repositório", FALHA, motivo(st, d))
        return False
    ctx["padrao"] = d["default_branch"]
    rel.add(A, "Repositório privado", OK if d.get("private") else AVISO, d.get("visibility", ""))
    metodos = [m for m, k in (("merge", "allow_merge_commit"), ("squash", "allow_squash_merge"),
                              ("rebase", "allow_rebase_merge")) if d.get(k)]
    rel.add(A, "Métodos de merge habilitados", INFO, ", ".join(metodos) or "?",
            "Registrar no teste de commit não assinado qual método foi usado")
    for u, desc in (("/actions/permissions/workflow", "Actions não pode aprovar PRs (repositório)"),):
        st, w = api.get(f"/repos/{r}{u}")
        if st == 200:
            rel.add(A, desc, FALHA if w.get("can_approve_pull_request_reviews") else OK,
                    f"can_approve_pull_request_reviews={w.get('can_approve_pull_request_reviews')}")
        else:
            rel.add(A, desc, NV, motivo(st, w))
    st, p = api.get(f"/repos/{r}/actions/permissions")
    if st == 200:
        rel.add(A, "GitHub Actions habilitado", OK if p.get("enabled") else FALHA, str(p.get("enabled")))
    st, lab = api.get(f"/repos/{r}/labels/mudanca-aprovada")
    rel.add(A, "Etiqueta 'mudanca-aprovada' existe", OK if st == 200 else FALHA, "" if st == 200 else motivo(st, lab))
    st, t = api.get(f"/repos/{r}/git/ref/tags/base-controle")
    rel.add(A, "Tag 'base-controle' existe", OK if st == 200 else FALHA,
            (t.get("object") or {}).get("sha", "")[:12] if st == 200 else motivo(st, t), "Marco inicial (Passo 8)")
    return True


def regras_branch(api, rel, r, ctx):
    A = "Regras da main"
    b = ctx["padrao"]
    regras, e = api.lista(f"/repos/{r}/rules/branches/{urllib.parse.quote(b, safe='')}")
    if regras is None:
        rel.add(A, f"Regras efetivas em '{b}'", FALHA, e)
        return
    tipos = {x["type"] for x in regras}
    ctx["rulesets_main"] = {x.get("ruleset_id") for x in regras if x.get("ruleset_id")}
    for tipo, desc in (("deletion", "Proibido apagar a branch"), ("non_fast_forward", "Proibido force push"),
                       ("required_signatures", "Commits assinados obrigatórios"),
                       ("pull_request", "PR obrigatório (sem push direto)"),
                       ("required_status_checks", "Verificações obrigatórias")):
        rel.add(A, desc, OK if tipo in tipos else FALHA, "", "IEC 62304 §8 / RDC 665 controle de projeto")
    prs = [x.get("parameters") or {} for x in regras if x["type"] == "pull_request"]
    if prs:
        n = max(p.get("required_approving_review_count", 0) for p in prs)
        rel.add(A, "Mínimo de 1 aprovação de outra pessoa", OK if n >= 1 else FALHA, f"{n}")
        for k, desc in (("dismiss_stale_reviews_on_push", "Aprovação anulada se o código mudar"),
                        ("require_code_owner_review", "Revisão de CODEOWNERS obrigatória"),
                        ("require_last_push_approval", "Último push aprovado por outra pessoa")):
            rel.add(A, desc, OK if any(p.get(k) for p in prs) else FALHA)
    checks = [c for x in regras if x["type"] == "required_status_checks"
              for c in (x.get("parameters") or {}).get("required_status_checks", [])]
    for nome in CHECKS:
        cs = [c for c in checks if c.get("context") == nome]
        if not cs:
            rel.add(A, f"Check obrigatório '{nome}'", FALHA, "ausente")
        elif all(c.get("integration_id") == ID_GITHUB_ACTIONS for c in cs):
            rel.add(A, f"Check obrigatório '{nome}' (só do GitHub Actions)", OK, "integration_id=15368")
        else:
            rel.add(A, f"Check obrigatório '{nome}' (só do GitHub Actions)", FALHA,
                    "aceita qualquer origem: um dev com Write pode criar um status verde falso pela API",
                    "Integridade do controle de mudança")


def rulesets(api, rel, r, ctx):
    A = "Rulesets"
    rs, e = api.lista(f"/repos/{r}/rulesets", includes_parents="true")
    if rs is None:
        rel.add(A, "Listar rulesets", FALHA, e)
        return
    detalhes = []
    for x in rs:
        st, d = api.get(f"/repos/{r}/rulesets/{x['id']}", includes_parents="true")
        detalhes.append(d if st == 200 else dict(x, _erro=motivo(st, d)))
    ctx["rulesets"] = detalhes
    for d in detalhes:
        rel.add(A, f"Ruleset '{d.get('name')}'", INFO,
                f"alvo={d.get('target')}, modo={d.get('enforcement')}, origem={d.get('source_type')}, "
                f"regras={','.join(sorted({y['type'] for y in d.get('rules', [])}))}")
        if d.get("enforcement") == "evaluate":
            rel.add(A, f"'{d.get('name')}' em modo Evaluate", AVISO, "não bloqueia nada; mude para Active")

    ids = ctx["ids_times"]
    lib_id = next((i for i, s in ids.items() if s == "liberacao"), None)
    # bypass dos rulesets que protegem a main
    for d in detalhes:
        if d.get("id") not in ctx.get("rulesets_main", set()):
            continue
        if "bypass_actors" not in d:
            rel.add(A, f"Bypass de '{d.get('name')}' (main) vazio", NV, "token sem permissão de admin")
        else:
            bp = d["bypass_actors"]
            rel.add(A, f"Bypass de '{d.get('name')}' (main) vazio", OK if not bp else FALHA,
                    ", ".join(descrever_bypass(b, ids) for b in bp) or "vazio", "Ninguém fura o fluxo")

    tags = [d for d in detalhes if d.get("target") == "tag" and d.get("enforcement") == "active"]
    for ref, nome in (("refs/tags/v1.0.0", "v*"), ("refs/tags/base-controle", "base-controle")):
        aplicaveis = [d for d in tags if cobre(d.get("conditions"), ref)]
        tem = lambda d, t: any(y["type"] == t for y in d.get("rules", []))  # noqa: E731
        # criação
        cria = [d for d in aplicaveis if tem(d, "creation")]
        if not cria:
            rel.add(A, f"Criação de tags {nome} restrita", FALHA, "qualquer um com Write cria versões")
        for d in cria:
            if "bypass_actors" not in d:
                rel.add(A, f"Criação de {nome}: só time liberacao", NV, "token sem permissão de admin")
                continue
            bp = d["bypass_actors"]
            outros = [b for b in bp if not (b.get("actor_type") == "Team" and b.get("actor_id") == lib_id)]
            if outros:
                sit, det = FALHA, "bypass inclui " + ", ".join(descrever_bypass(b, ids) for b in outros)
            elif not bp:
                sit, det = AVISO, "ninguém consegue criar versões: adicione o time liberacao no bypass"
            else:
                sit, det = OK, "bypass = liberacao"
            rel.add(A, f"Criação de {nome}: só time liberacao ('{d.get('name')}')", sit, det)
        # imutabilidade: precisa de ruleset com update+deletion SEM bypass
        for t, desc in (("deletion", "apagar"), ("update", "mover")):
            com = [d for d in aplicaveis if tem(d, t)]
            sem_bypass = [d for d in com if "bypass_actors" in d and not d["bypass_actors"]]
            if sem_bypass:
                rel.add(A, f"Ninguém consegue {desc} tags {nome}", OK, f"'{sem_bypass[0].get('name')}' sem bypass")
            elif not com:
                rel.add(A, f"Ninguém consegue {desc} tags {nome}", FALHA, "regra ausente")
            elif any("bypass_actors" not in d for d in com):
                rel.add(A, f"Ninguém consegue {desc} tags {nome}", NV, "token sem permissão de admin")
            else:
                quem = {descrever_bypass(b, ids) for d in com for b in d["bypass_actors"]}
                rel.add(A, f"Ninguém consegue {desc} tags {nome}", FALHA,
                        f"{', '.join(sorted(quem))} pode {desc} versões (o bypass vale para o ruleset inteiro). "
                        "Separe criação e imutabilidade em dois rulesets", "Versões liberadas não podem mudar")


def ambiente(api, rel, r, ctx):
    A = "Ambiente producao"
    st, env = api.get(f"/repos/{r}/environments/producao")
    if st != 200:
        rel.add(A, "Ambiente 'producao' existe", FALHA, motivo(st, env))
        return
    pol = env.get("deployment_branch_policy")
    if not pol:
        rel.add(A, "Restrito a tags v*", FALHA, "qualquer branch/tag pode usar o ambiente")
    elif pol.get("protected_branches"):
        rel.add(A, "Restrito a tags v*", FALHA, "configurado como 'Protected branches only'")
    else:
        ps, e = api.lista(f"/repos/{r}/environments/producao/deployment-branch-policies", key="branch_policies")
        if ps is None:
            rel.add(A, "Restrito a tags v*", NV, e)
        else:
            tag_v = any(p.get("type") == "tag" and p.get("name") == "v*" for p in ps)
            outros = [f"{p.get('type')}:{p.get('name')}" for p in ps
                      if not (p.get("type") == "tag" and p.get("name") == "v*")]
            rel.add(A, "Restrito a tags v*", OK if tag_v and not outros else (AVISO if tag_v else FALHA),
                    "extras: " + ", ".join(outros) if outros else ("tag:v*" if tag_v else "sem regra tag:v*"),
                    "Senhas de produção só para versões liberadas")
    sec, e = api.lista(f"/repos/{r}/environments/producao/secrets", key="secrets")
    if sec is None:
        rel.add(A, "Segredos de deploy no ambiente", NV, e)
    else:
        sit = INFO if sec or ctx["modo"] == "sandbox" else AVISO
        rel.add(A, "Segredos de deploy no ambiente", sit, ", ".join(s["name"] for s in sec) or "nenhum")


def variaveis_e_segredos(api, rel, r, org, ctx):
    A = "Variáveis e segredos"
    vs = {}
    for u in (f"/repos/{r}/actions/organization-variables", f"/repos/{r}/actions/variables"):
        lst, e = api.lista(u, key="variables")
        if lst is None:
            rel.add(A, f"Ler variáveis ({u.rsplit('/', 1)[-1]})", NV, e)
        for v in lst or []:
            vs[v["name"]] = v.get("value", "")  # as do repositório sobrescrevem as da organização
    for n in VARIAVEIS:
        rel.add(A, f"Variável {n}", OK if vs.get(n, "").strip() else FALHA, vs.get(n, "(ausente)"))
    blq = vs.get("BLOQUEAR_AUTOLIBERACAO", "true").strip().lower()
    rel.add(A, "BLOQUEAR_AUTOLIBERACAO ligado", AVISO if blq == "false" else OK,
            blq if "BLOQUEAR_AUTOLIBERACAO" in vs else "ausente (padrão true)",
            "Se 'false', justificar no SOP")
    ml = ctx["membros"].get("liberacao")
    al = nomes(vs.get("APROVADORES_LIBERACAO"))
    if ml is not None and al:
        rel.add(A, "APROVADORES_LIBERACAO = membros do time liberacao", OK if al == ml else AVISO,
                f"variável={sorted(al)} time={sorted(ml)}")
    mq = ctx["membros"].get("qualidade")
    am = nomes(vs.get("APROVADORES_MUDANCA"))
    if mq is not None and am:
        fora = am - mq
        rel.add(A, "APROVADORES_MUDANCA estão no time qualidade", OK if not fora else AVISO,
                "fora do time: " + ", ".join(sorted(fora)) if fora else "")
    for login in sorted(al | am):
        st, _ = api.get(f"/orgs/{org}/members/{login}")
        if st == 404:
            rel.add(A, f"Aprovador '{login}' é membro da organização", FALHA, "não é membro")
    nomes_sec = set()
    for u in (f"/repos/{r}/actions/secrets", f"/repos/{r}/actions/organization-secrets"):
        lst, e = api.lista(u, key="secrets")
        if lst is None:
            rel.add(A, f"Ler segredos ({u.rsplit('/', 1)[-1]})", NV, e)
        nomes_sec |= {s["name"] for s in lst or []}
    rel.add(A, "Segredo TOKEN_REVISAO_ACESSOS", OK if "TOKEN_REVISAO_ACESSOS" in nomes_sec else FALHA)
    extras = sorted(nomes_sec - {"TOKEN_REVISAO_ACESSOS"})
    if extras:
        rel.add(A, "Segredos fora do ambiente producao", AVISO, ", ".join(extras),
                "Confirme que nenhum é senha de deploy (essas ficam só no ambiente)")


def arquivos(api, rel, r, ctx):
    A = "Arquivos do kit"
    ctx["hashes"] = {}
    conteudo = {}
    for p in ARQUIVOS:
        st, d = api.get(f"/repos/{r}/contents/{p}", ref=ctx["padrao"])
        if st != 200 or not isinstance(d, dict) or "content" not in d:
            rel.add(A, p, FALHA, "ausente na branch principal" if st == 404 else motivo(st, d))
            continue
        raw = base64.b64decode(d["content"])
        conteudo[p] = raw.decode("utf-8", "replace")
        ctx["hashes"][p] = hashlib.sha256(raw).hexdigest()
    ok_arqs = [p for p in ARQUIVOS if p in conteudo]
    rel.add(A, "Arquivos presentes", OK if len(ok_arqs) == len(ARQUIVOS) else FALHA,
            f"{len(ok_arqs)}/{len(ARQUIVOS)}")
    co = conteudo.get(".github/CODEOWNERS", "")
    if co:
        rel.add(A, "CODEOWNERS com o nome da organização", FALHA if "SUA-ORG" in co else OK,
                "ainda tem 'SUA-ORG'" if "SUA-ORG" in co else "")
        st, err = api.get(f"/repos/{r}/codeowners/errors", ref=ctx["padrao"])
        if st == 200:
            es = err.get("errors") or []
            rel.add(A, "CODEOWNERS sem erros (GitHub)", OK if not es else FALHA,
                    "; ".join(f"linha {x.get('line')}: {x.get('message', x.get('kind', ''))}"[:160] for x in es))
        else:
            rel.add(A, "CODEOWNERS sem erros (GitHub)", NV, motivo(st, err))
    ci = conteudo.get(".github/workflows/ci.yml", "")
    if ci:
        rel.add(A, "ci.yml com testes reais", FALHA if "Configure os testes do projeto" in ci else OK,
                "passo 'Rodar testes' ainda é o modelo" if "Configure os testes do projeto" in ci else "")
    lib = conteudo.get(".github/workflows/liberacao.yml", "")
    if lib:
        modelo = "substitua este passo pelo deploy real" in lib
        rel.add(A, "liberacao.yml com deploy real", (INFO if ctx["modo"] == "sandbox" else FALHA) if modelo else OK,
                "passo 'Publicar versão' ainda é o modelo" if modelo else "")
        rel.add(A, "Kit v2 (versão anterior = último deploy publicado)",
                OK if "evidencias.py liberadas" in lib else AVISO,
                "" if "evidencias.py liberadas" in lib else "kit antigo: mudanças de versão bloqueada escapam")

    wfs, e = api.lista(f"/repos/{r}/actions/workflows", key="workflows")
    if wfs is None:
        rel.add(A, "Workflows ativos", NV, e)
    else:
        estado = {w["path"]: w.get("state") for w in wfs}
        for p in WORKFLOWS:
            rel.add(A, f"Workflow ativo: {p.rsplit('/', 1)[-1]}", OK if estado.get(p) == "active" else FALHA,
                    estado.get(p, "não encontrado"))
        for p in (".github/workflows/retrato-diario.yml", ".github/workflows/revisao-acessos.yml"):
            st, runs = api.get(f"/repos/{r}/actions/workflows/{p.rsplit('/', 1)[-1]}/runs", per_page=1)
            ult = ((runs or {}).get("workflow_runs") or [None])[0] if st == 200 else None
            if ult:
                rel.add(A, f"Última execução de {p.rsplit('/', 1)[-1]}",
                        OK if ult.get("conclusion") == "success" else AVISO,
                        f"{ult.get('conclusion')} em {ult.get('created_at')} {ult.get('html_url')}")
            else:
                rel.add(A, f"Última execução de {p.rsplit('/', 1)[-1]}", AVISO, "nunca rodou")


def assinaturas(api, rel, ctx):
    A = "Assinatura de commits"
    pessoas = set().union(*[m for m in ctx["membros"].values() if m]) if ctx["membros"] else set()
    for u in sorted(pessoas):
        st1, ssh = api.get(f"/users/{u}/ssh_signing_keys")
        st2, gpg = api.get(f"/users/{u}/gpg_keys")
        if st1 != 200 and st2 != 200:
            rel.add(A, f"'{u}' tem chave de assinatura", NV, motivo(st1, ssh))
            continue
        n = len(ssh or []) if st1 == 200 else 0
        n += len(gpg or []) if st2 == 200 else 0
        rel.add(A, f"'{u}' tem chave de assinatura", OK if n else AVISO,
                f"{n} chave(s)" if n else "sem chave: os commits dele ficarão Unverified e serão bloqueados")


def releases(api, rel, r):
    A = "Releases"
    st, imu = api.get(f"/repos/{r}/immutable-releases")
    if st == 200 and isinstance(imu, dict) and "enabled" in imu:
        rel.add(A, "Release immutability", OK if imu["enabled"] else INFO,
                "ligado" if imu["enabled"] else "desligado (opcional, recomendado com liberação por tag)")
    else:
        rel.add(A, "Release immutability", NV, "confira na tela: Settings → General → Releases")
    rs, e = api.lista(f"/repos/{r}/releases")
    if rs is None:
        rel.add(A, "Releases e pacotes de evidência", NV, e)
        return
    for x in rs[:10]:
        tem = any(a.get("name", "").startswith("evidencias-") for a in x.get("assets", []))
        rel.add(A, f"Release {x.get('tag_name')} tem pacote de evidências", OK if tem else AVISO,
                "" if tem else "sem evidencias-*.zip (versão bloqueada ou falha no workflow?)")


# ------------------------------------------------------------------ Google Cloud (opcional)
def _gcloud(*args):
    p = subprocess.run(["gcloud", *args, "--format=json"], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        return None, (p.stderr.strip().splitlines() or ["erro"])[-1]
    return json.loads(p.stdout or "null"), None


def _achar(d, *chaves):
    alvo = {c.replace("_", "").lower() for c in chaves}
    if isinstance(d, dict):
        for k, v in d.items():
            if k.replace("_", "").lower() in alvo:
                return v
        for v in d.values():
            r = _achar(v, *chaves)
            if r is not None:
                return r
    return None


def segundos(txt):
    m = re.fullmatch(r"(\d+)\s*([ydhms]?)", (txt or "").strip().lower())
    if not m:
        raise ValueError(f"prazo inválido: {txt} (use 10y, 365d, 1d…)")
    mult = {"y": 31557600, "d": 86400, "h": 3600, "m": 60, "s": 1, "": 1}[m.group(2)]
    return int(m.group(1)) * mult


def cofre(rel, bucket, ctx, minimo, org):
    A = "Cofre GCP"
    if not shutil.which("gcloud"):
        rel.add(A, f"Bucket {bucket}", NV, "gcloud não instalado/logado nesta máquina")
        return
    d, e = _gcloud("storage", "buckets", "describe", f"gs://{bucket}")
    if d is None:
        rel.add(A, f"Bucket {bucket} existe", FALHA, e)
        return
    rel.add(A, "Região", INFO, str(_achar(d, "location")))
    pap = str(_achar(d, "public_access_prevention", "publicAccessPrevention"))
    rel.add(A, "Acesso público bloqueado", OK if pap.lower() == "enforced" else FALHA, pap)
    ubla = _achar(d, "uniform_bucket_level_access", "uniformBucketLevelAccess")
    ubla = _achar(ubla, "enabled") if isinstance(ubla, dict) else ubla
    rel.add(A, "Acesso uniforme no bucket", OK if ubla in (True, "true", "True") else AVISO, str(ubla))
    per = _achar(d, "retentionPeriod", "retention_period")
    trav = _achar(d, "isLocked", "is_locked")
    if per is None:
        rel.add(A, "Prazo de retenção definido", FALHA, "bucket sem retenção: arquivos podem ser apagados")
    else:
        s = int(re.sub(r"\D", "", str(per)) or 0)
        rel.add(A, "Prazo de retenção definido", OK if s >= minimo else FALHA,
                f"{s / 86400:.0f} dias (mínimo pedido: {minimo / 86400:.0f})", "SOP Retenção de registros")
        travado = trav in (True, "true", "True")
        if ctx["modo"] == "producao":
            rel.add(A, "Prazo de retenção TRAVADO (Bucket Lock)", OK if travado else FALHA, str(trav))
        else:
            rel.add(A, "Prazo NÃO travado no sandbox", AVISO if travado else OK, str(trav))
    pol, e = _gcloud("storage", "buckets", "get-iam-policy", f"gs://{bucket}")
    if pol is None:
        rel.add(A, "Permissões do bucket", NV, e)
    else:
        for b in pol.get("bindings", []):
            for m in b.get("members", []):
                if m in ("allUsers", "allAuthenticatedUsers"):
                    rel.add(A, "Bucket não é público", FALHA, f"{m} → {b['role']}")
                elif m.startswith("principalSet://"):
                    rel.add(A, f"GitHub só grava ({m.rsplit('/', 1)[-1]})",
                            OK if b["role"] == "roles/storage.objectCreator" else FALHA, b["role"])
    prov = ctx.get("wif")
    if prov:
        p, e = _gcloud("iam", "workload-identity-pools", "providers", "describe", prov)
        cond = (p or {}).get("attributeCondition", "")
        rel.add(A, "Federação restrita à organização do GitHub",
                NV if p is None else (OK if "repository_owner" in cond and org.lower() in cond.lower() else FALHA),
                e or cond)


# ------------------------------------------------------------------ relatório
def escrever(rel, ctx, args, usuario, pasta):
    agora = dt.datetime.now(dt.timezone.utc)
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    base = pasta / f"verificacao-{args.repo.replace('/', '_')}-{agora:%Y%m%dT%H%M%SZ}"
    eu = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    cab = {"repositorio": args.repo, "modo": args.modo, "executado_por": usuario,
           "executado_em_utc": agora.isoformat(timespec="seconds"), "bucket": args.bucket,
           "sha256_do_verificador": eu,
           "totais": {s: rel.total(s) for s in (OK, FALHA, AVISO, NV, INFO)}}
    md = [f"# Verificação da configuração — {args.repo}", "",
          f"- **Modo:** {args.modo}", f"- **Executado por:** {usuario}",
          f"- **Data/hora (UTC):** {cab['executado_em_utc']}",
          f"- **SHA-256 do verificador:** `{eu}`",
          "- **Totais:** " + ", ".join(f"{k} {v}" for k, v in cab["totais"].items()), "",
          "| ID | Área | Item | Situação | Detalhe | Requisito |", "|---|---|---|---|---|---|"]
    for i in rel.itens:
        det = str(i["detalhe"]).replace("|", "/").replace("\n", " ")
        md.append(f"| {i['id']} | {i['area']} | {i['item']} | {ICONE[i['situacao']]} {i['situacao']} | {det} | {i['requisito']} |")
    md += ["", "## Impressão digital dos arquivos do kit na branch principal", "", "| Arquivo | SHA-256 |", "|---|---|"]
    md += [f"| `{p}` | `{h}` |" for p, h in sorted(ctx.get("hashes", {}).items())]
    md += ["", "Assinatura do responsável: ____________________   Data: ___/___/______", ""]
    Path(f"{base}.md").write_text("\n".join(md), encoding="utf-8")
    Path(f"{base}.json").write_text(json.dumps({**cab, "itens": rel.itens, "arquivos": ctx.get("hashes", {})},
                                               ensure_ascii=False, indent=2), encoding="utf-8")
    linhas = [f"{hashlib.sha256(Path(f'{base}{x}').read_bytes()).hexdigest()}  {Path(f'{base}{x}').name}"
              for x in (".md", ".json")]
    Path(f"{base}.sha256").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return base


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, help="ORG/REPOSITORIO")
    ap.add_argument("--modo", choices=("sandbox", "producao"), default="sandbox")
    ap.add_argument("--bucket", help="nome do bucket de evidências (opcional; usa o gcloud)")
    ap.add_argument("--retencao-minima", default="1d", help="prazo mínimo esperado no bucket: 10y, 365d, 1d…")
    ap.add_argument("--saida", default="relatorios-verificacao")
    a = ap.parse_args(argv)
    if a.repo.count("/") != 1:
        ap.error("--repo deve ser ORG/REPOSITORIO")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token and shutil.which("gh"):
        token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True).stdout.strip()
    if not token:
        sys.exit("Sem token: rode 'gh auth login' (como dono da organização) ou defina GH_TOKEN.")
    api = Api(token)
    st, eu = api.get("/user")
    usuario = (eu or {}).get("login", "?") if st == 200 else "?"
    org, repo = a.repo.split("/")
    ctx = {"modo": a.modo, "ids_times": {}, "membros": {}}
    rel = Relatorio()
    print(f"Verificando {a.repo} (modo {a.modo}) como {usuario}\n")

    organizacao(api, rel, org, ctx)
    times(api, rel, org, org, repo, ctx)
    if repositorio(api, rel, a.repo, ctx):
        regras_branch(api, rel, a.repo, ctx)
        rulesets(api, rel, a.repo, ctx)
        ambiente(api, rel, a.repo, ctx)
        variaveis_e_segredos(api, rel, a.repo, org, ctx)
        arquivos(api, rel, a.repo, ctx)
        assinaturas(api, rel, ctx)
        releases(api, rel, a.repo)
    if a.bucket:
        vs, _ = api.lista(f"/repos/{a.repo}/actions/variables", key="variables")
        vo, _ = api.lista(f"/repos/{a.repo}/actions/organization-variables", key="variables")
        todas = {v["name"]: v.get("value") for v in (vo or []) + (vs or [])}
        ctx["wif"] = todas.get("GCP_WIF_PROVIDER")
        cofre(rel, a.bucket, ctx, segundos(a.retencao_minima), org)

    base = escrever(rel, ctx, a, usuario, a.saida)
    print(f"\nTotais: OK {rel.total(OK)} | FALHA {rel.total(FALHA)} | AVISO {rel.total(AVISO)} | "
          f"NÃO VERIFICADO {rel.total(NV)}")
    print(f"Relatório: {base}.md  (+ .json e .sha256)")
    return 1 if rel.total(FALHA) else 0


if __name__ == "__main__":
    sys.exit(main())
