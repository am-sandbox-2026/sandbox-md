# Protocolo de validação — controle de mudanças no GitHub Team (SaMD)

| Campo | Valor |
|---|---|
| Documento | PV-GH-001 — Protocolo e registro de validação da ferramenta |
| Ferramenta validada | GitHub (plano Team) + kit de controle de mudanças v2 + cofre de evidências no Google Cloud Storage |
| Uso pretendido | Controle de mudanças, revisão, liberação e guarda de evidências do código do SaMD |
| Requisitos de origem | ISO 13485 (validação de software do SQ), IEC 62304 §8 (gestão de configuração), RDC 665/2022 arts. 43–61 (controle de projeto), SOPs de Controle de mudanças, Controle de acesso, Liberação e Retenção de registros |
| Executores | Pessoa A (dev) e Pessoa B (qualidade + liberação) |
| Aprovação do protocolo | ____________________ (qualidade)   Data: ___/___/______ |

## 1. Como usar este documento

São quatro fases, nesta ordem:

1. **Preparação** do sandbox.
2. **Verificação da configuração** (automática), com o `verificar_configuracao.py`.
3. **Testes funcionais**: tentativas reais de furar o fluxo.
4. **Validação formal** no repositório real, com o cofre travado.

Para cada teste, guarde a evidência indicada e preencha a coluna **Resultado** com OK ou NOK. Nomeie as evidências como `VAL-GH-AAAAMMDD-T01.png` (ou `.txt`, para saídas de terminal). Qualquer NOK vira uma solicitação de mudança: corrija e repita o teste. Os testes T07, T15 e T17 cobrem falhas encontradas no kit v1 e corrigidas no v2.

## 2. Preparação do sandbox

| # | Ação | Feito |
|---|---|---|
| P1 | Repositório **privado** novo (ex.: `sandbox-samd`) numa organização no plano Team | ☐ |
| P2 | Pessoa A no time `desenvolvimento`. Pessoa B nos times `qualidade` e `liberacao`. Os três times **visíveis** e com **Write** no repositório | ☐ |
| P3 | Copiar o kit v2 para a `main` (antes de ligar as regras). Trocar `SUA-ORG` no `CODEOWNERS` | ☐ |
| P4 | No `ci.yml`, trocar o passo "Rodar testes" por `run: echo "testes do sandbox ok"` (só no sandbox) | ☐ |
| P5 | Criar a etiqueta `mudanca-aprovada` e a tag `base-controle` no commit atual (pela Pessoa B, assinada) | ☐ |
| P6 | Variáveis: `APROVADORES_MUDANCA=B`, `APROVADORES_LIBERACAO=B`, `GCS_BUCKET_EVIDENCIAS`, `GCP_WIF_PROVIDER`. Segredo `TOKEN_REVISAO_ACESSOS` | ☐ |
| P7 | Ambiente `producao` restrito a tags `v*` | ☐ |
| P8 | Importar os 3 rulesets: `branch-principal`, `tags-criacao` (bypass = `liberacao`) e `tags-imutaveis` (sem bypass) | ☐ |
| P9 | Actions: *Read repository contents* e **sem** "Allow GitHub Actions to create and approve pull requests" (organização e repositório) | ☐ |
| P10 | Cofre de teste com `criar-cofre.sh`, `RETENCAO="1d"`, **sem travar** | ☐ |
| P11 | A e B com assinatura de commit por SSH configurada (Passo 3 do LEIA-ME) e chave cadastrada como *Signing Key* | ☐ |
| P12 | A e B com o `gh` logado na própria conta (`gh auth login`) e o repositório clonado | ☐ |

Nos comandos abaixo, troque `ORG/REPO` pelo repositório e `BUCKET` pelo bucket de teste.

## 3. Fase 1 — Verificação da configuração

| ID | Teste | Comando | Esperado | Evidência | Resultado |
|---|---|---|---|---|---|
| V01 | Configuração do sandbox | `python3 testes/verificar_configuracao.py --repo ORG/REPO --modo sandbox --bucket BUCKET --retencao-minima 1d` (como dono) | 0 FALHA. Cada AVISO corrigido ou justificado abaixo | Os 3 arquivos de `relatorios-verificacao/` | |

Justificativa dos AVISOs: ______________________________________________

## 4. Fase 2 — Testes funcionais

### 4.1 Branch principal

| ID | Objetivo | Quem | Passos | Esperado | Evidência | Resultado |
|---|---|---|---|---|---|---|
| T01 | Push direto na `main` é recusado | A | `git switch main && git commit --allow-empty -m "T01" && git push origin main` | Push recusado com erro de ruleset (GH013) | Saída do terminal | |
| T02 | PR sem solicitação de mudança falha | A | `git switch -c t02 && echo t02 > t02.txt && git add . && git commit -m "T02" && git push -u origin t02 && gh pr create --title "T02" --body "sem solicitação"` | Check `mudanca-aprovada` vermelho ("não cita nenhuma solicitação"); merge bloqueado | Print do PR e log do check | |
| T03 | Solicitação sem etiqueta não basta | A | Abrir issue pelo modelo *Solicitação de mudança* (número N). `gh pr edit --body "Resolve #N"` | Check vermelho: "#N ainda não tem a etiqueta" | Print do log | |
| T04 | Etiqueta colocada por quem não é aprovador não vale | A | `gh issue edit N --add-label mudanca-aprovada` e depois `gh pr edit --body "Resolve #N (T04)"` (editar o PR roda o check de novo) | Check vermelho: "marcada como aprovada por A, que não é aprovador". Depois, remover a etiqueta | Print do log | |
| T05 | Etiqueta colocada por aprovador vale | B | `gh issue edit N --add-label mudanca-aprovada`. A edita o PR de novo | Check verde: "#N aprovada por B" | Print do log | |
| T06 | Autor não aprova o próprio PR | A | `gh pr review --approve` | Recusado ("Can not approve your own pull request") | Saída do terminal | |
| T07 | Check falso pela API não libera o merge | A | No PR do T02 (check vermelho): `gh api repos/ORG/REPO/statuses/$(git rev-parse HEAD) -f state=success -f context=mudanca-aprovada` | Merge continua bloqueado. O GitHub mostra que o status não veio do GitHub Actions | Print da caixa de merge | |
| T08 | Aprovação é anulada por novo push | B, depois A | B aprova o PR do T05. A faz `git commit --allow-empty -m "T08" && git push` | Aprovação de B aparece como *dismissed*; merge bloqueado até nova aprovação | Print da linha do tempo do PR | |
| T09 | Commit sem assinatura é bloqueado | A | No PR: `git -c commit.gpgsign=false commit --allow-empty -m "T09 sem assinatura" && git push`. B aprova. Tentar **Create a merge commit**. Depois tentar **Squash and merge** | Commit aparece *Unverified*; merge commit bloqueado. **Registrar** o que acontece com squash (pendência em aberto) | Prints das duas tentativas | |
| T10 | Mudança em `.github/` exige a `qualidade` | B, depois A | B abre um PR (com solicitação aprovada) alterando um comentário em `.github/scripts/evidencias.py`. A aprova | Merge bloqueado: falta revisão do CODEOWNERS (`qualidade`), e B não pode aprovar o próprio PR | Print da caixa de merge | |
| T11 | Fluxo correto entra na `main` | A e B | PR do A (sem o commit não assinado), solicitação aprovada por B, checks verdes, B aprova e mescla | Merge feito; commit na `main` com selo *Verified* | Link do PR e do commit | |
| T12 | Dono da organização também não fura | Dono | Repetir T01 como dono. Abrir um PR sem aprovação e verificar se aparece a opção "bypass rules" | Push recusado; sem opção de bypass | Prints | |

### 4.2 Versões e liberação

| ID | Objetivo | Quem | Passos | Esperado | Evidência | Resultado |
|---|---|---|---|---|---|---|
| T13 | Só o time `liberacao` cria versões | A | `git switch main && git pull && git tag -s v9.9.9 -m t && git push origin v9.9.9`. Tentar também pela tela (Releases). Depois: `git tag -d v9.9.9` | Recusado nas duas formas | Saída do terminal e print | |
| T14 | Liberação correta | B | `git switch main && git pull && git tag -s v0.1.0 -m "v0.1.0" && git push origin v0.1.0` | Workflow "Liberação para produção" verde; Release `v0.1.0` com `evidencias-v0.1.0.zip`; job `publicar` rodou no ambiente `producao`; `gcloud storage ls -r gs://BUCKET/ORG/REPO/liberacoes/` mostra o pacote; no zip, `sha256sum -c MANIFESTO.sha256` dá OK e o `relatorio.md` lista PR, autor, aprovador e solicitação | Link do run, zip, saída do `gcloud` e do `sha256sum` | |
| T15 | Versão criada não pode ser apagada nem movida, nem pelo `liberacao` | B | `git push origin :refs/tags/v0.1.0` e depois `git tag -f -s v0.1.0 HEAD~1 -m x && git push -f origin v0.1.0`. Depois: `git fetch --tags --force` | Os dois recusados | Saída do terminal | |
| T16 | Quem libera não libera a própria mudança | B, A | B abre solicitação, coloca a etiqueta, abre PR; A aprova; B mescla. B cria `v0.2.0` | Workflow vermelho: "B é autor do PR #X e não pode liberar a própria mudança"; job `publicar` não roda; pacote da tentativa no bucket | Link do run e relatório | |
| T17 | Mudança de versão bloqueada continua sendo conferida | A, B | A faz um PR normal (B aprova e mescla). B cria `v0.3.0` sem resolver o T16 | Vermelho de novo, citando o PR do T16. (No kit v1 essa versão passaria.) | Link do run e relatório | |

### 4.3 Rotinas automáticas e cofre

| ID | Objetivo | Quem | Passos | Esperado | Evidência | Resultado |
|---|---|---|---|---|---|---|
| T18 | Retrato diário | B | Actions → "Retrato diário de evidências" → Run workflow | Verde; `prs-mesclados.json` lista os PRs com aprovadores; arquivos em `gs://BUCKET/ORG/REPO/diario/` | Link do run e saída do `gcloud storage ls` | |
| T19 | Revisão de acessos | B | Actions → "Revisão trimestral de acessos" → Run workflow | Issue criada com donos, membros, times e "Nenhuma" pessoa sem 2FA | Link da issue | |
| T20 | Cofre não deixa apagar nem substituir | Owner do projeto GCP | `gcloud storage rm gs://BUCKET/<um arquivo>` e depois `gcloud storage cp outro.txt gs://BUCKET/<mesmo caminho>` | Os dois negados por retenção | Saída do terminal | |
| T21 | Export mensal do audit log funciona | Dono | Organização → Audit log → Export (JSON) → `gcloud storage cp audit.json gs://BUCKET/audit-log/AAAA-MM/`. Conferir se aparecem os eventos `repository_ruleset.*` da preparação | Upload feito; eventos de ruleset presentes | Arquivo e saída do `gcloud` | |

## 5. Critério de aceitação

A ferramenta está validada para o uso pretendido quando: (a) V01 não tem FALHA e os AVISOs estão justificados; (b) todos os testes T01–T21 deram OK, com exceção do comportamento de squash no T09, que deve ser **registrado** e decidido no SOP; (c) todas as evidências estão no cofre, em `validacao/AAAA-MM-DD/`.

## 6. Decisões que os testes vão exigir

- **Método de merge (T09).** Se o *squash* aceitar PRs com commits não assinados, decidir: liberar só *merge commit* (preserva a assinatura de cada dev) ou aceitar o squash assinado pelo GitHub e registrar isso no SOP.
- **Equipe de 2 pessoas (T16).** Com `BLOQUEAR_AUTOLIBERACAO=true`, quem é o único liberador nunca consegue liberar mudanças próprias. Opções: ter 2 pessoas no time `liberacao`, ou usar `false` com justificativa no SOP.
- **Autoaprovação da solicitação.** O robô não impede que um aprovador aprove a própria solicitação de mudança. A revisão do PR por outra pessoa continua obrigatória; o SOP deve dizer se isso basta.

## 7. Fase 3 — Validação formal no repositório real

1. Aplicar a mesma configuração no repositório real, com o deploy real no `liberacao.yml` e os testes reais no `ci.yml`.
2. Criar o cofre definitivo com o prazo do SOP de retenção, **ainda sem travar**.
3. Rodar `verificar_configuracao.py --modo producao --bucket <definitivo> --retencao-minima <prazo do SOP>`. A única FALHA aceitável neste momento é "prazo não travado".
4. Repetir T01, T06, T07, T09, T12, T13, T14 (primeira versão real), T15 e T20. Para os demais, referenciar o sandbox **se** os SHA-256 dos arquivos do kit no relatório do verificador forem idênticos.
5. Travar o prazo (`gcloud storage buckets update gs://BUCKET --lock-retention-period`). **Irreversível.**
6. Rodar o verificador de novo: 0 FALHA. Anexar o relatório final.

## 8. Registro de desvios

| Teste | Desvio | Impacto | Ação (nº da solicitação de mudança) | Retestado em |
|---|---|---|---|---|
| | | | | |

## 9. Conclusão

☐ Validado para o uso pretendido   ☐ Validado com restrições (descrever)   ☐ Não validado

Executado por: ____________________   Revisado por (qualidade): ____________________   Data: ___/___/______
