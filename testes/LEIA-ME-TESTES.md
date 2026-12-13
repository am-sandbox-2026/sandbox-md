# Testes de validação do GitHub Team (SaMD)

São duas fases. As duas geram evidência para o relatório de validação da ferramenta (ISO 13485, validação de software do sistema da qualidade).

1. **Verificação da configuração (automática):** `verificar_configuracao.py`. Lê a configuração e diz o que está certo ou errado. Não altera nada.
2. **Testes funcionais (manuais):** tentativas reais de furar o fluxo, com duas pessoas. O roteiro está em `protocolo-validacao.md`.

## Como rodar o verificador

Precisa de Python 3.9+ e do GitHub CLI (`gh`). Rode **logado como dono da organização**: alguns itens (2FA, plano, bypass dos rulesets, segredos) só aparecem para donos.

```bash
gh auth login                                   # uma vez, como dono da organização

# Sandbox
python3 testes/verificar_configuracao.py --repo MINHA-ORG/sandbox-samd --modo sandbox \
  --bucket empresa-evidencias-samd-teste --retencao-minima 1d

# Repositório real (validação formal)
python3 testes/verificar_configuracao.py --repo MINHA-ORG/meu-produto --modo producao \
  --bucket empresa-evidencias-samd --retencao-minima 10y
```

- `--bucket` é opcional. Para usá-lo, rode numa máquina com o `gcloud` logado com uma conta que leia o bucket (ou no Cloud Shell, enviando o script).
- O modo `producao` é mais rígido: exige o deploy real no `liberacao.yml` e o prazo do bucket **travado**.

## Como ler o resultado

| Situação | Significado | O que fazer |
|---|---|---|
| ✅ OK | Atende | Nada |
| ❌ FALHA | Não atende o controle | Corrigir antes dos testes funcionais |
| ⚠️ AVISO | Atende, mas com risco ou desvio | Corrigir ou justificar por escrito no relatório |
| ❔ NAO_VERIFICADO | O token não conseguiu ler | Rodar como dono ou conferir na tela e anotar |
| ℹ️ INFO | Informação para o registro | Nada |

O script sai com código 1 se houver alguma FALHA.

## O que guardar como evidência

Na pasta `relatorios-verificacao/` ficam três arquivos por execução:

- `verificacao-...md`: relatório legível, com campo para assinatura;
- `verificacao-...json`: o mesmo conteúdo, para máquinas;
- `verificacao-...sha256`: impressão digital dos dois. Confira com `sha256sum -c verificacao-...sha256`.

Suba os três no cofre (`gs://BUCKET/validacao/AAAA-MM-DD/`) e anexe ao relatório de validação. O relatório também lista o SHA-256 de cada arquivo do kit na `main`: se esses valores forem iguais entre o sandbox e o repositório real, a configuração testada é a mesma.

## Quando rodar de novo

- Sempre que mudar rulesets, times, variáveis, ambiente ou workflows;
- Mensalmente, junto com o export do audit log (barato, e pega mudanças feitas por donos).
