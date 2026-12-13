#!/usr/bin/env python3
"""
Robô de conferência e coleta de evidências — GitHub plano Team / SaMD.

Subcomandos:
  checar-pr   Confere se um pull request está ligado a uma solicitação de mudança
              aprovada (etiqueta "mudanca-aprovada" colocada por um aprovador).
  liberacao   Confere se uma versão (tag vX.Y.Z) pode ser liberada e monta o
              pacote de evidências da versão.
  liberadas   Lista as versões publicadas com sucesso no ambiente de produção
              (base para saber o que mudou desde a última liberação real).
  diario      Tira um "retrato" diário: PRs mesclados e suas aprovações,
              execuções de CI, regras de proteção ativas e versões publicadas.
  acessos     Gera o relatório da revisão periódica de acessos da organização.

Usa só a biblioteca padrão do Python. O token vem da variável de ambiente GH_TOKEN.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
ETIQUETA_APROVADA = "mudanca-aprovada"


# ---------------------------------------------------------------- GitHub API
class GitHub:
    def __init__(self, token):
        if not token:
            sys.exit("::error::GH_TOKEN não definido.")
        self.token = token

    def _req(self, url):
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "evidencias-samd",
        })
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r), r.headers.get("Link", "") or ""

    def get(self, path, **params):
        url = f"{API}{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
        return self._req(url)[0]

    def paginate(self, path, key=None, stop=None, **params):
        params.setdefault("per_page", 100)
        url = f"{API}{path}?" + urllib.parse.urlencode(params)
        while url:
            data, link = self._req(url)
            for item in (data[key] if key else data):
                if stop and stop(item):
                    return
                yield item
            m = re.search(r'<([^>]+)>;\s*rel="next"', link)
            url = m.group(1) if m else None

    def tentar(self, fn, *args, **kwargs):
        """Para dados opcionais: devolve (dados, None) ou (None, mensagem de erro)."""
        try:
            r = fn(*args, **kwargs)
            return (list(r) if not isinstance(r, (dict, list)) else r), None
        except urllib.error.HTTPError as e:
            return None, f"HTTP {e.code}: {e.reason}"
        except Exception as e:  # noqa: BLE001
            return None, str(e)


# ---------------------------------------------------------------- utilidades
def agora():
    return dt.datetime.now(dt.timezone.utc)


def data_iso(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def lista(texto):
    return {x.strip().lower() for x in (texto or "").split(",") if x.strip()}


def issues_citadas(*textos):
    nums = set()
    for t in textos:
        nums.update(int(n) for n in re.findall(r"(?<![\w/])#(\d+)\b", t or ""))
    return sorted(nums)


def aprovadores_do_pr(reviews, autor):
    """Última decisão de cada revisor (comentários simples não anulam aprovação)."""
    ultimo = {}
    for r in reviews:
        u = (r.get("user") or {}).get("login")
        if not u or u.lower() == (autor or "").lower():
            continue
        if r.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            ultimo[u] = r["state"]
    return sorted(u for u, s in ultimo.items() if s == "APPROVED")


def resumo_revisoes(reviews):
    return [{"revisor": (r.get("user") or {}).get("login"),
             "decisao": r.get("state"),
             "em": r.get("submitted_at"),
             "commit": (r.get("commit_id") or "")[:12]} for r in reviews]


def salvar(pasta, nome, conteudo):
    p = Path(pasta) / nome
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(conteudo, str):
        p.write_text(conteudo, encoding="utf-8")
    else:
        p.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2), encoding="utf-8")


def manifesto(pasta):
    """Lista de impressões digitais (SHA-256): prova que nada foi alterado depois."""
    linhas = []
    for p in sorted(Path(pasta).rglob("*")):
        if p.is_file() and p.name != "MANIFESTO.sha256":
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            linhas.append(f"{h}  {p.relative_to(pasta).as_posix()}")
    salvar(pasta, "MANIFESTO.sha256", "\n".join(linhas) + "\n")


def erro(msg):
    print(f"::error::{msg}")


# ---------------------------------------------------------------- checar-pr
def mudanca_aprovada(gh, repo, numero_issue, aprovadores):
    """Devolve (ok, detalhe). Ok se a etiqueta foi colocada por um aprovador e continua lá."""
    try:
        issue = gh.get(f"/repos/{repo}/issues/{numero_issue}")
    except urllib.error.HTTPError:
        return False, f"#{numero_issue} não encontrada"
    if "pull_request" in issue:
        return False, f"#{numero_issue} é um pull request, não uma solicitação de mudança"
    etiquetas = {l["name"] for l in issue.get("labels", [])}
    if ETIQUETA_APROVADA not in etiquetas:
        return False, f"#{numero_issue} ainda não tem a etiqueta '{ETIQUETA_APROVADA}'"
    quem = None
    for ev in gh.paginate(f"/repos/{repo}/issues/{numero_issue}/events"):
        if ev.get("event") == "labeled" and (ev.get("label") or {}).get("name") == ETIQUETA_APROVADA:
            quem = (ev.get("actor") or {}).get("login")  # fica com a mais recente
    if not quem:
        return False, f"não foi possível saber quem aprovou #{numero_issue}"
    if quem.lower() not in aprovadores:
        return False, f"#{numero_issue} foi marcada como aprovada por {quem}, que não é aprovador"
    return True, f"#{numero_issue} aprovada por {quem}"


def cmd_checar_pr(a):
    gh = GitHub(os.environ.get("GH_TOKEN"))
    aprov = lista(os.environ.get("APROVADORES", ""))
    if not aprov:
        erro("Variável APROVADORES_MUDANCA não configurada no repositório/organização.")
        return 1
    pr = gh.get(f"/repos/{a.repo}/pulls/{a.pr}")
    citadas = [n for n in issues_citadas(pr.get("title"), pr.get("body")) if n != a.pr]
    if not citadas:
        erro("O PR não cita nenhuma solicitação de mudança. Escreva 'Resolve #<número>' na descrição.")
        return 1
    resultados = [mudanca_aprovada(gh, a.repo, n, aprov) for n in citadas]
    for ok, det in resultados:
        print(("OK: " if ok else "Pendente: ") + det)
    if any(ok for ok, _ in resultados):
        return 0
    erro("Nenhuma solicitação citada está aprovada. Peça a um aprovador para colocar a etiqueta "
         f"'{ETIQUETA_APROVADA}' e depois edite o PR ou rode a verificação de novo.")
    return 1


# ---------------------------------------------------------------- liberacao
def coletar_prs(gh, repo, shas, padrao):
    prs, sem_pr = {}, []
    for sha in shas:
        assoc = gh.get(f"/repos/{repo}/commits/{sha}/pulls")
        mesclados = [p for p in assoc if p.get("merged_at") and p["base"]["ref"] == padrao]
        if not mesclados:
            sem_pr.append(sha)
        for p in mesclados:
            prs.setdefault(p["number"], p)
    detalhes = []
    for n, p in sorted(prs.items()):
        reviews = list(gh.paginate(f"/repos/{repo}/pulls/{n}/reviews"))
        autor = (p.get("user") or {}).get("login")
        detalhes.append({
            "numero": n,
            "titulo": p.get("title"),
            "autor": autor,
            "link": p.get("html_url"),
            "mesclado_em": p.get("merged_at"),
            "commit_mesclado": p.get("merge_commit_sha"),
            "aprovadores": aprovadores_do_pr(reviews, autor),
            "solicitacoes_citadas": [x for x in issues_citadas(p.get("title"), p.get("body")) if x != n],
            "revisoes": resumo_revisoes(reviews),
        })
    return detalhes, sem_pr


def cmd_liberacao(a):
    gh = GitHub(os.environ.get("GH_TOKEN"))
    padrao = gh.get(f"/repos/{a.repo}")["default_branch"]
    shas = [l.strip() for l in Path(a.commits).read_text().splitlines() if l.strip()]
    prs, sem_pr = coletar_prs(gh, a.repo, shas, padrao)

    problemas = []
    aprov = lista(os.environ.get("APROVADORES", ""))
    bloquear = os.environ.get("BLOQUEAR", "true").strip().lower() != "false"
    if not aprov:
        problemas.append("Variável APROVADORES_LIBERACAO não configurada.")
    elif a.liberador.lower() not in aprov:
        problemas.append(f"{a.liberador} não está na lista de pessoas autorizadas a liberar versões.")
    for sha in sem_pr:
        problemas.append(f"O commit {sha[:12]} entrou na branch principal sem pull request.")
    for p in prs:
        if not p["aprovadores"]:
            problemas.append(f"O PR #{p['numero']} foi mesclado sem aprovação de outra pessoa.")
        if bloquear and (p["autor"] or "").lower() == a.liberador.lower():
            problemas.append(f"{a.liberador} é autor do PR #{p['numero']} e não pode liberar a própria mudança.")
    if not shas:
        problemas.append("Nenhuma mudança encontrada desde a versão anterior.")

    checks, erro_checks = gh.tentar(gh.get, f"/repos/{a.repo}/commits/{a.sha}/check-runs", per_page=100)
    checks_resumo = [{"nome": c["name"], "status": c["status"], "resultado": c["conclusion"],
                      "link": c.get("html_url")} for c in (checks or {}).get("check_runs", [])]
    sbom, erro_sbom = gh.tentar(gh.get, f"/repos/{a.repo}/dependency-graph/sbom")

    situacao = "APROVADA" if not problemas else "BLOQUEADA"
    out = a.saida
    salvar(out, "versao.json", {
        "repositorio": a.repo, "versao": a.tag, "commit": a.sha,
        "versao_anterior": a.anterior or None, "liberada_por": a.liberador,
        "gerado_em": agora().isoformat(), "situacao": situacao, "problemas": problemas,
        "commits_incluidos": shas,
    })
    salvar(out, "mudancas.json", prs)
    salvar(out, "testes-e-verificacoes.json", checks_resumo if checks else {"erro": erro_checks})
    if sbom:
        salvar(out, "sbom-spdx.json", sbom)

    r = [f"# Pacote de evidências — {a.tag}", "",
         f"- **Repositório:** {a.repo}",
         f"- **Commit:** `{a.sha}`",
         f"- **Versão anterior:** {a.anterior or '(nenhuma — primeira versão controlada)'}",
         f"- **Liberada por:** {a.liberador}",
         f"- **Gerado em (UTC):** {agora():%Y-%m-%d %H:%M}",
         f"- **Situação:** **{situacao}**", ""]
    if problemas:
        r += ["## Problemas que impediram a liberação", ""] + [f"- {x}" for x in problemas] + [""]
    r += ["## Mudanças incluídas", "",
          "| PR | Título | Autor | Aprovado por | Solicitações |", "|---|---|---|---|---|"]
    for p in prs:
        tit = (p["titulo"] or "").replace("|", "/")
        sol = ", ".join(f"#{x}" for x in p["solicitacoes_citadas"]) or "—"
        r.append(f"| [#{p['numero']}]({p['link']}) | {tit} | {p['autor']} | "
                 f"{', '.join(p['aprovadores']) or '**ninguém**'} | {sol} |")
    r += ["", "## Testes e verificações automáticas deste commit", ""]
    if checks:
        r += [f"- {c['nome']}: {c['resultado'] or c['status']}" for c in checks_resumo] or ["- (nenhuma)"]
    else:
        r.append(f"- Não foi possível obter: {erro_checks}")
    r += ["", "## Lista de componentes de terceiros (SOUP/SBOM)", "",
          "- Arquivo `sbom-spdx.json` incluído." if sbom else f"- Não foi possível gerar: {erro_sbom}",
          "", "A integridade destes arquivos pode ser conferida pelo `MANIFESTO.sha256`.", ""]
    salvar(out, "relatorio.md", "\n".join(r))
    manifesto(out)

    print(f"Situação da versão {a.tag}: {situacao}")
    for x in problemas:
        erro(x)
    return 0 if not problemas else 1


# ---------------------------------------------------------------- liberadas
def cmd_liberadas(a):
    """Lista (mais recente primeiro) as versões publicadas com sucesso no ambiente: 'sha<TAB>ref'.
    Erros de API derrubam o passo de propósito: sem saber a última versão publicada, não libera."""
    gh = GitHub(os.environ.get("GH_TOKEN"))
    vistos = set()
    for d in gh.paginate(f"/repos/{a.repo}/deployments", environment=a.ambiente):
        sha, ref = d.get("sha"), d.get("ref") or ""
        if not sha or sha in vistos:
            continue
        status = gh.get(f"/repos/{a.repo}/deployments/{d['id']}/statuses", per_page=1)
        if status and status[0].get("state") == "success":
            vistos.add(sha)
            print(f"{sha}\t{ref}")
    return 0


# ---------------------------------------------------------------- diario
def cmd_diario(a):
    gh = GitHub(os.environ.get("GH_TOKEN"))
    desde = agora() - dt.timedelta(days=a.dias)
    prs = []
    for p in gh.paginate(f"/repos/{a.repo}/pulls", state="closed", sort="updated", direction="desc",
                         stop=lambda p: data_iso(p["updated_at"]) < desde):
        if not p.get("merged_at") or data_iso(p["merged_at"]) < desde:
            continue
        reviews = list(gh.paginate(f"/repos/{a.repo}/pulls/{p['number']}/reviews"))
        autor = (p.get("user") or {}).get("login")
        prs.append({"numero": p["number"], "titulo": p["title"], "autor": autor,
                    "destino": p["base"]["ref"], "mesclado_em": p["merged_at"],
                    "commit_mesclado": p.get("merge_commit_sha"),
                    "aprovadores": aprovadores_do_pr(reviews, autor),
                    "revisoes": resumo_revisoes(reviews)})

    runs, e_runs = gh.tentar(gh.paginate, f"/repos/{a.repo}/actions/runs", key="workflow_runs",
                             created=f">={desde.date().isoformat()}")
    runs_resumo = [{"fluxo": r.get("name"), "evento": r.get("event"), "branch": r.get("head_branch"),
                    "commit": r.get("head_sha"), "resultado": r.get("conclusion"),
                    "por": (r.get("actor") or {}).get("login"), "em": r.get("created_at"),
                    "link": r.get("html_url")} for r in (runs or [])]

    regras, e_regras = gh.tentar(gh.get, f"/repos/{a.repo}/rulesets", includes_parents="true")
    regras_det = []
    for rs in regras or []:
        d, e = gh.tentar(gh.get, f"/repos/{a.repo}/rulesets/{rs['id']}")
        regras_det.append(d or {"id": rs["id"], "nome": rs.get("name"), "erro": e})

    versoes, e_versoes = gh.tentar(gh.get, f"/repos/{a.repo}/releases", per_page=20)

    out = a.saida
    salvar(out, "prs-mesclados.json", prs)
    salvar(out, "execucoes-ci.json", runs_resumo if runs is not None else {"erro": e_runs})
    salvar(out, "regras-de-protecao.json", regras_det if regras is not None else {"erro": e_regras})
    salvar(out, "versoes.json", [{"tag": v["tag_name"], "publicada_em": v.get("published_at"),
                                   "por": (v.get("author") or {}).get("login")} for v in versoes]
           if versoes is not None else {"erro": e_versoes})
    salvar(out, "resumo.json", {"repositorio": a.repo, "periodo_desde": desde.isoformat(),
                                 "gerado_em": agora().isoformat(), "prs_mesclados": len(prs),
                                 "prs_sem_aprovacao": [p["numero"] for p in prs if not p["aprovadores"]],
                                 "regras_ativas": len(regras_det)})
    manifesto(out)
    sem = [p["numero"] for p in prs if not p["aprovadores"]]
    for n in sem:
        print(f"::warning::PR #{n} foi mesclado sem aprovação registrada.")
    print(f"Retrato gerado: {len(prs)} PR(s) mesclado(s), {len(runs_resumo)} execução(ões) de CI.")
    return 0


# ---------------------------------------------------------------- acessos
def cmd_acessos(a):
    gh = GitHub(os.environ.get("GH_TOKEN"))
    org = a.org
    donos = sorted(u["login"] for u in gh.paginate(f"/orgs/{org}/members", role="admin"))
    membros = sorted(u["login"] for u in gh.paginate(f"/orgs/{org}/members", role="member"))
    sem2fa, e2fa = gh.tentar(gh.paginate, f"/orgs/{org}/members", filter="2fa_disabled")
    externos, eext = gh.tentar(gh.paginate, f"/orgs/{org}/outside_collaborators")
    times = []
    for t in gh.paginate(f"/orgs/{org}/teams"):
        ms, e = gh.tentar(gh.paginate, f"/orgs/{org}/teams/{t['slug']}/members")
        times.append((t["name"], sorted(m["login"] for m in ms) if ms is not None else None, e))

    hoje = agora().date().isoformat()
    r = [f"Revisão periódica de acessos da organização **{org}**, gerada em {hoje}.", "",
         "**Como fazer:** confira cada pessoa. Marque a caixa se o acesso ainda é necessário. "
         "Se não for, remova a pessoa (use o modelo *Desligamento / remoção de acesso*) e anote aqui. "
         "Ao terminar, comente **\"Revisão concluída\"** e feche esta issue. Ela é o registro da revisão.", "",
         "## Donos da organização (acesso total)", ""]
    r += [f"- [ ] @{u}" for u in donos] + ["", "## Membros", ""]
    r += [f"- [ ] @{u}" for u in membros] or ["- (nenhum)"]
    r += ["", "## Colaboradores externos (não são membros, mas acessam repositórios)", ""]
    if externos is None:
        r.append(f"- Não foi possível listar ({eext}). Confira manualmente.")
    else:
        r += [f"- [ ] @{u['login']}" for u in externos] or ["- (nenhum)"]
    r += ["", "## Pessoas SEM verificação em duas etapas (2FA)", ""]
    if sem2fa is None:
        r.append(f"- Não foi possível verificar ({e2fa}). Confira manualmente.")
    else:
        r += [f"- ⚠️ @{u['login']} — resolver antes de fechar esta revisão" for u in sem2fa] or ["- Nenhuma ✅"]
    r += ["", "## Times e quem está em cada um", ""]
    for nome, ms, e in times:
        r.append(f"**{nome}:** " + (", ".join(f"@{m}" for m in ms) if ms is not None else f"(erro: {e})"))
    r += ["", "## Conferir também (fora do GitHub)", "",
          "- [ ] Lista de aprovadores (variáveis `APROVADORES_MUDANCA` e `APROVADORES_LIBERACAO`) está correta",
          "- [ ] Acessos no Google Cloud/servidores batem com a lista acima",
          "- [ ] Tokens pessoais usados pelos robôs ainda são necessários e têm validade em dia", ""]
    salvar(".", a.saida, "\n".join(r))
    print(f"Relatório salvo em {a.saida}")
    return 0


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("checar-pr")
    s.add_argument("--repo", required=True)
    s.add_argument("--pr", required=True, type=int)
    s.set_defaults(fn=cmd_checar_pr)

    s = sub.add_parser("liberacao")
    s.add_argument("--repo", required=True)
    s.add_argument("--tag", required=True)
    s.add_argument("--sha", required=True)
    s.add_argument("--anterior", default="")
    s.add_argument("--commits", required=True, help="arquivo com um SHA por linha")
    s.add_argument("--liberador", required=True)
    s.add_argument("--saida", required=True)
    s.set_defaults(fn=cmd_liberacao)

    s = sub.add_parser("liberadas")
    s.add_argument("--repo", required=True)
    s.add_argument("--ambiente", default="producao")
    s.set_defaults(fn=cmd_liberadas)

    s = sub.add_parser("diario")
    s.add_argument("--repo", required=True)
    s.add_argument("--dias", type=int, default=2)
    s.add_argument("--saida", required=True)
    s.set_defaults(fn=cmd_diario)

    s = sub.add_parser("acessos")
    s.add_argument("--org", required=True)
    s.add_argument("--saida", default="revisao-acessos.md")
    s.set_defaults(fn=cmd_acessos)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
