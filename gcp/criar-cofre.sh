#!/usr/bin/env bash
# Cria o cofre de evidências no Google Cloud e deixa o GitHub entrar nele SEM senha.
# Rode no Cloud Shell (console do Google Cloud → ícone ">_" no topo), por alguém com papel
# de Owner no projeto. Preencha as variáveis abaixo antes.
set -euo pipefail

PROJETO="seu-projeto-id"                      # ID do projeto no Google Cloud
REGIAO="southamerica-east1"                   # São Paulo
BUCKET="empresa-evidencias-samd"              # nome único no mundo todo
ORG_GITHUB="SUA-ORG"                          # organização no GitHub
REPOS_GITHUB=("SUA-ORG/SEU-REPOSITORIO")      # repositórios que podem gravar no cofre
RETENCAO="10y"                                # prazo definido no SOP de retenção de registros

gcloud config set project "$PROJETO"
NUM=$(gcloud projects describe "$PROJETO" --format='value(projectNumber)')
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com storage.googleapis.com

echo "== 1. Cofre: bucket privado com prazo de retenção (nada pode ser apagado antes do prazo)"
gcloud storage buckets create "gs://$BUCKET" \
  --location="$REGIAO" \
  --uniform-bucket-level-access \
  --public-access-prevention \
  --retention-period="$RETENCAO"

echo "== 2. Confiança no GitHub (Workload Identity Federation) — só para a sua organização"
gcloud iam workload-identity-pools create github \
  --location=global --display-name="GitHub Actions"
gcloud iam workload-identity-pools providers create-oidc github-org \
  --location=global --workload-identity-pool=github \
  --display-name="GitHub $ORG_GITHUB" \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.repository_owner=assertion.repository_owner" \
  --attribute-condition="assertion.repository_owner == '$ORG_GITHUB'"

echo "== 3. Permissão: os repositórios só podem GRAVAR arquivos novos (não podem ler, trocar nem apagar)"
for REPO in "${REPOS_GITHUB[@]}"; do
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
    --role=roles/storage.objectCreator \
    --member="principalSet://iam.googleapis.com/projects/$NUM/locations/global/workloadIdentityPools/github/attribute.repository/$REPO"
done

cat <<FIM

Pronto. Cadastre no GitHub (Configurações → Secrets and variables → Actions → Variables):

  GCS_BUCKET_EVIDENCIAS = $BUCKET
  GCP_WIF_PROVIDER      = projects/$NUM/locations/global/workloadIdentityPools/github/providers/github-org

Depois de testar tudo (Passo 9 do LEIA-ME), TRAVE o prazo de retenção.
ATENÇÃO: é irreversível. O prazo não poderá mais ser reduzido nem removido, e o bucket
só poderá ser apagado quando todos os arquivos tiverem cumprido o prazo.

  gcloud storage buckets update gs://$BUCKET --lock-retention-period
FIM
