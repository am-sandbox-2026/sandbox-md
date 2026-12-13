# Kit de controle de mudanças no GitHub Team, para SaMD

Este kit faz no plano **Team** o que o Enterprise faria de forma nativa:

| No Enterprise | Neste kit (Team) |
|---|---|
| Porteiro: aprovação obrigatória antes de ir para produção | Só o time de liberação pode criar versões. Um robô confere tudo antes de publicar. |
| Câmera: histórico longo e enviado automaticamente | Um robô tira um retrato diário e cada versão gera um pacote de evidências. Tudo vai para um cofre no Google Cloud onde nada pode ser apagado. |
| Crachá: login corporativo (SSO) | 2FA obrigatório, modelo de desligamento e revisão trimestral de acessos aberta automaticamente. |

> Este kit implementa a parte de **ferramenta**. Ele não substitui os procedimentos escritos (SOPs) do sistema da qualidade. Os SOPs devem descrever este mesmo fluxo e apontar para estes controles como evidência.

---

## Como funciona no dia a dia

1. **Alguém pede uma mudança.** Abre uma issue usando o modelo *Solicitação de mudança*, com o quê, o porquê e a análise de risco.
2. **Um aprovador autoriza.** Coloca a etiqueta `mudanca-aprovada` na solicitação.
3. **O dev faz a mudança** numa branch separada e abre um *pull request* (PR) escrevendo `Resolve #número-da-solicitação`.
4. **Robôs conferem o PR.** Os testes precisam passar, e a solicitação citada precisa ter sido aprovada por alguém da lista de aprovadores.
5. **Outra pessoa revisa e aprova o PR.** Se alguém mexer no código depois da aprovação, ela é anulada e precisa ser feita de novo.
6. **O PR entra na branch principal.** Ninguém, nem administrador, consegue colocar código lá de outro jeito.
7. **Liberação.** Alguém do time de liberação cria uma versão (`v1.4.0`). O robô de liberação então:
   - confere que todas as mudanças da versão tiveram PR aprovado;
   - confere que quem libera está autorizado e não é autor das mudanças;
   - gera o **pacote de evidências** (mudanças, aprovadores, solicitações, testes, lista de componentes de terceiros) e guarda no cofre;
   - só então publica.

---

## Passo a passo de implantação

### Passo 1. Organização no GitHub

Em **Configurações da organização**:

1. **Authentication security** → marque *Require two-factor authentication*.
2. **Member privileges** → *Base permissions*: **No permission**. O acesso passa a ser dado só pelos times.
3. **Teams** → crie três times **visíveis** (*Visible*, não *Secret*). Numa startup pequena a mesma pessoa pode estar em mais de um. A regra que importa é que ninguém aprove o próprio trabalho.
   - `desenvolvimento`: quem programa.
   - `qualidade`: quem aprova solicitações de mudança e alterações nos robôs.
   - `liberacao`: quem pode criar versões para produção.

   Dê aos **três** times permissão **Write** no repositório (Configurações do repositório → *Collaborators and teams*). Sem isso o GitHub ignora o time no `CODEOWNERS` (a revisão obrigatória da `qualidade` some sem aviso) e o time `liberacao` não consegue criar versões. Não dê **Admin** a nenhum time.
4. Mantenha **só 2 donos** (owners). Anote quem são no SOP de controle de acesso.
5. **Actions → General** (na organização e no repositório): *Workflow permissions* = **Read repository contents**, e **desmarque** *Allow GitHub Actions to create and approve pull requests*. Senão um workflow poderia aprovar PRs no lugar de uma pessoa.

### Passo 2. Copiar os arquivos para o repositório

Copie a pasta `.github/` deste kit para a raiz do repositório. Depois:

- No `.github/CODEOWNERS`, troque `SUA-ORG` pelo nome da organização.
- No `.github/workflows/ci.yml`, troque o passo **Rodar testes** pelos testes reais do projeto.
- No `.github/workflows/liberacao.yml`, troque o passo **Publicar versão** pelo deploy real.
- Crie a etiqueta `mudanca-aprovada` em **Issues → Labels → New label**.

Faça isso **antes** do Passo 5. Depois que as regras estiverem ligadas, toda mudança, inclusive nestes arquivos, precisará passar pelo fluxo.

### Passo 3. Assinatura dos commits (cada dev faz uma vez)

Toda alteração passa a levar uma assinatura digital que comprova quem a fez. O jeito mais simples é usar a mesma chave SSH que o dev já usa:

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
git config --global tag.gpgsign true
```

Depois, no GitHub: **Settings → SSH and GPG keys → New SSH key**, com *Key type* = **Signing Key**, colando a mesma chave pública.

### Passo 4. Variáveis e segredos

Em **Configurações da organização → Secrets and variables → Actions**. Também pode ser no repositório.

**Variables:**

| Nome | O que colocar | Exemplo |
|---|---|---|
| `APROVADORES_MUDANCA` | Usuários que podem aprovar solicitações de mudança | `maria,joao` |
| `APROVADORES_LIBERACAO` | Usuários que podem liberar versões (os mesmos do time `liberacao`) | `maria` |
| `BLOQUEAR_AUTOLIBERACAO` | `true` impede liberar versão com mudança própria. Use `false` só se o time for pequeno demais e isso estiver justificado no SOP. | `true` |
| `GCS_BUCKET_EVIDENCIAS` | Nome do cofre no Google Cloud (Passo 7). Se ficar vazio, nada vai para o cofre. | `empresa-evidencias-samd` |
| `GCP_WIF_PROVIDER` | Identificador do provedor de identidade criado no Passo 7. O script mostra o valor. | `projects/1234…/locations/global/workloadIdentityPools/github/providers/github-org` |

**Secret:**

| Nome | O que é |
|---|---|
| `TOKEN_REVISAO_ACESSOS` | Token de um **dono** da organização, usado só para ler a lista de membros. Crie em **Settings → Developer settings → Fine-grained tokens**: *Resource owner* = a organização, permissão de organização **Members: Read-only**. Anote a data de validade no calendário para renovar. |

> Só donos e administradores conseguem alterar essas variáveis. Toda alteração fica registrada no histórico da organização (*audit log*).

### Passo 5. Ligar as regras de proteção

Em **Configurações da organização → Repository → Rulesets** (vale para vários repositórios), ou em **Configurações do repositório → Rules → Rulesets** (vale só para ele):

1. **New ruleset → Import a ruleset** → escolha `regras/branch-principal.json`. Se for na organização, selecione os repositórios do produto em *Target repositories*.
2. **Import a ruleset** → `regras/tags-criacao.json`. Depois de importar, em **Bypass list** adicione o time **`liberacao`**. É isso que faz só esse time poder criar versões.
3. **Import a ruleset** → `regras/tags-imutaveis.json`. **Não** adicione ninguém na *Bypass list*.
4. Confira que só o ruleset `tags-de-versao-criacao` tem alguém na *Bypass list* (o time `liberacao`). Nem administradores devem estar nos outros.

> **Por que dois rulesets para as tags?** No GitHub, quem está na *Bypass list* pula **todas** as regras daquele ruleset. Se criar, alterar e apagar ficassem juntos, o time `liberacao` também poderia apagar ou mover uma versão já publicada.

O que essas regras fazem:
- Na branch principal: proíbem enviar código direto (é obrigatório passar por PR) e exigem 1 aprovação de outra pessoa, mais a do dono do código (CODEOWNERS). A aprovação é anulada se o código mudar depois. Exigem também os testes e a solicitação aprovada passando, e commits assinados. As duas verificações só valem se vierem do **GitHub Actions** (`integration_id` 15368): ninguém consegue "fingir" um check verde pela API. Ninguém consegue apagar nem reescrever o histórico.
- Nas versões (`v*`): só o time `liberacao` cria. Ninguém, nem o time `liberacao`, altera ou apaga uma versão já criada.

### Passo 6. Ambiente de produção

Em **Configurações do repositório → Environments → New environment** → nome `producao`:

- *Deployment branches and tags* → **Selected branches and tags** → **Add rule** → tipo **Tag**, padrão `v*`.
- Coloque aqui as senhas e chaves de deploy (*Environment secrets*), e não nos segredos gerais.

Com isso, as senhas de produção só ficam disponíveis para versões criadas pelo time de liberação.

### Passo 7. Cofre de evidências no Google Cloud

O cofre é um bucket do Cloud Storage com **prazo de retenção**: nenhum arquivo pode ser apagado ou substituído antes do prazo. Depois de **travado** (*Bucket Lock*), nem o dono do projeto consegue reduzir ou remover esse prazo.

O script `gcp/criar-cofre.sh` faz tudo de uma vez:

1. Abra o **Cloud Shell** no console do Google Cloud (ícone `>_` no topo). Quem rodar precisa ser Owner do projeto.
2. Envie o arquivo `gcp/criar-cofre.sh` (menu ⋮ → *Upload*) e preencha as variáveis no início:
   - projeto;
   - nome do bucket;
   - organização e repositórios do GitHub;
   - prazo de retenção, conforme o SOP. Ele deve cobrir a vida útil do produto.
3. Rode `bash criar-cofre.sh`. O script:
   - cria o bucket privado em São Paulo com o prazo de retenção;
   - configura o Google Cloud para confiar nos robôs **da sua organização** no GitHub. Não há senha nem chave guardada: cada execução recebe uma credencial que vale poucos minutos;
   - dá aos repositórios permissão **só de gravar arquivos novos**. Eles não conseguem ler, substituir nem apagar.
4. No fim, o script mostra os valores de `GCS_BUCKET_EVIDENCIAS` e `GCP_WIF_PROVIDER` para cadastrar no Passo 4.
5. **Só depois dos testes do Passo 9**, trave o prazo com o comando que o script mostra no final. Isso é **irreversível**: o prazo não poderá mais ser reduzido, e o bucket só poderá ser apagado quando todos os arquivos tiverem cumprido o prazo. Antes de travar, o prazo ainda pode ser ajustado.

### Passo 8. Marco inicial

Antes da primeira versão controlada, um membro do time `liberacao` cria a tag `base-controle` no último commit **anterior** à adoção do fluxo:

```bash
git tag -s base-controle -m "Início do controle de mudanças"
git push origin base-controle
```

Assim, a primeira versão (`v1.0.0`, por exemplo) só vai conferir as mudanças feitas a partir daí.

---

## Como liberar uma versão

**Jeito recomendado (tag assinada):** quem é do time `liberacao`, com a `main` atualizada:

```bash
git switch main && git pull
git tag -s v1.4.0 -m "Versão 1.4.0"
git push origin v1.4.0
```

O robô cria o Release sozinho, já com o pacote de evidências anexado. A tag assinada também prova quem liberou.

**Pela tela (alternativa):** **Releases → Draft a new release → Choose a tag** → digite `v1.4.0` → *Create new tag on publish* → escolha a branch principal → **Publish release**. Nesse caso o robô anexa o pacote ao Release depois de publicado. Isso **não** funciona se a opção *Release immutability* estiver ligada no repositório.

> **Releases imutáveis (opcional, recomendado):** em Configurações do repositório → *General* → **Release immutability**. Depois de publicado, o Release e a tag não podem ser alterados nem apagados por ninguém. Se ligar, libere sempre pelo jeito recomendado (tag pelo terminal).

> **Versão bloqueada:** se o robô ficar vermelho, a tag e o Release continuam existindo, mas nada foi para produção. Edite as notas do Release para começar com "BLOQUEADA — não usar", corrija o problema e libere a próxima versão (`v1.4.1`). A próxima versão confere de novo todas as mudanças desde a última versão que realmente foi para produção.

Depois acompanhe em **Actions → Liberação para produção**:

- 🟢 **Verde:** a versão foi conferida, documentada e publicada. O pacote de evidências fica anexado ao Release e guardado no cofre.
- 🔴 **Vermelho:** o relatório diz o motivo, por exemplo "o PR #42 foi mesclado sem aprovação". A tentativa também fica registrada.

---

## Rotinas que continuam manuais

| Quando | O quê | Onde fica o registro |
|---|---|---|
| Toda saída de pessoa | Abrir issue com o modelo *Desligamento* e cumprir o checklist | A própria issue |
| Trimestral (issue abre sozinha) | Conferir a lista de acessos, remover quem não precisa e fechar a issue | Issue com a etiqueta `revisao-de-acessos` |
| Mensal | Dono da organização: **Configurações → Audit log → Export (JSON)** e guardar no cofre, na pasta `audit-log/` (pelo console do Cloud Storage → *Upload*) | Cofre no Google Cloud |
| Sempre que mudar algo nas regras | Registrar a mudança e o motivo, e refazer os testes do Passo 9 | Solicitação de mudança |

O export mensal existe porque, no plano Team, o histórico da organização fica guardado por pouco tempo e não pode ser enviado automaticamente.

---

## Passo 9. Testes de validação da ferramenta

A ISO 13485 pede que o software usado no sistema da qualidade seja validado. Faça os testes abaixo e guarde as evidências (prints ou links) num relatório de validação. Repita sempre que mudar regras ou workflows.

Antes dos testes funcionais, rode o verificador automático da configuração (pasta `testes/`, veja `testes/LEIA-ME-TESTES.md`). Ele confere organização, times, rulesets, ambiente, variáveis, arquivos e cofre, e gera um relatório com impressão digital (SHA-256) para anexar à validação. O roteiro completo, com os testes extras abaixo, está no protocolo de validação.

| # | Teste | Resultado esperado |
|---|---|---|
| 1 | Tentar `git push` direto na branch principal | Recusado |
| 2 | Abrir PR sem citar solicitação | Verificação `mudanca-aprovada` falha e o merge fica bloqueado |
| 3 | Citar solicitação sem a etiqueta, ou com a etiqueta colocada por quem não é aprovador | Bloqueado |
| 4 | Tentar aprovar o próprio PR | O GitHub não permite |
| 5 | Mudar o código depois de aprovado | A aprovação é anulada |
| 6 | Enviar commit sem assinatura | Bloqueado |
| 7 | Alguém fora do time `liberacao` cria tag `v9.9.9` | Recusado |
| 8 | Liberador cria versão contendo PR de autoria própria | Liberação bloqueada, com motivo no relatório |
| 9 | Liberação correta | Publicada; pacote anexado ao Release e presente no cofre do Google Cloud |
| 10 | Tentar apagar um arquivo do cofre, mesmo como Owner do projeto | Negado (o arquivo ainda está dentro do prazo de retenção) |
| 11 | Rodar *Revisão trimestral de acessos* manualmente (Actions → Run workflow) | Issue criada com a lista correta |
| 12 | Dev cria pela API um status falso `mudanca-aprovada` = success no commit do PR | Merge continua bloqueado (o check não veio do GitHub Actions) |
| 13 | PR que altera `.github/` aprovado só por quem não é da `qualidade` | Merge bloqueado (falta revisão do CODEOWNERS) |
| 14 | Membro do `liberacao` tenta apagar ou mover uma tag `v*` já criada | Recusado |
| 15 | Depois de uma versão bloqueada, liberar a seguinte sem resolver o motivo do bloqueio | Bloqueada de novo (a mudança pendente continua sendo conferida) |

---

## Limitações honestas

- **Donos da organização** conseguem alterar as regras. As alterações ficam no *audit log* (por isso o export mensal) e no histórico do ruleset. Mantenha poucos donos e registre por que cada alteração foi feita.
- A aprovação de mudança é uma **etiqueta**. O robô confere quem a colocou, mas a lista de aprovadores é mantida à mão, nas variáveis.
- O pacote de evidências cobre o que está no GitHub. Requisitos, análise de riscos e documentos do produto continuam sendo controlados pelo sistema da qualidade, que pode inclusive usar uma pasta `docs/` neste mesmo repositório, sob as mesmas regras.

## Conteúdo do kit

```
.github/
  CODEOWNERS                      quem revisa cada parte
  pull_request_template.md        modelo de PR
  ISSUE_TEMPLATE/
    solicitacao-de-mudanca.yml    formulário de pedido de mudança
    desligamento.yml              checklist de retirada de acessos
    config.yml                    obriga o uso dos modelos
  workflows/
    ci.yml                        testes + conferência da solicitação aprovada
    liberacao.yml                 o "porteiro" da produção
    retrato-diario.yml            a "câmera": retrato diário para o cofre
    revisao-acessos.yml           revisão trimestral de acessos
  scripts/
    evidencias.py                 o robô usado pelos workflows (só Python padrão)
regras/
  branch-principal.json           regra de proteção da branch principal
  tags-criacao.json               só o time liberacao cria versões (bypass = liberacao)
  tags-imutaveis.json             ninguém altera nem apaga versões (sem bypass)
testes/
  verificar_configuracao.py       confere a configuração e gera relatório de evidência
  LEIA-ME-TESTES.md               como rodar o verificador
gcp/
  criar-cofre.sh                  cria o cofre no Google Cloud e a entrada sem senha do GitHub
```
