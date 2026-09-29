#!/usr/bin/env bash
# 第一次部署前执行一次：在 Google Cloud 上创建虚拟机、防火墙和静态 IP。
# e2-micro + 30GB 标准磁盘 在 us-west1 / us-central1 / us-east1 属于免费档。
set -euo pipefail

VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
REGION="${ZONE%-*}"

PROJECT="$(gcloud config get-value project 2>/dev/null)"
SA="evolve-vm@$PROJECT.iam.gserviceaccount.com"

gcloud services enable compute.googleapis.com secretmanager.googleapis.com

# 虚拟机专用的服务账号：只能读取下面两个密钥，没有其他权限
if ! gcloud iam service-accounts describe "$SA" >/dev/null 2>&1; then
    gcloud iam service-accounts create evolve-vm --display-name "Evolve 后端虚拟机"
fi

# 密钥放在 Secret Manager，服务器启动时读取，不写到磁盘上
if ! gcloud secrets describe evolve-openai-api-key >/dev/null 2>&1; then
    read -rsp "请输入 OpenAI API Key（输入时不显示）: " OPENAI_KEY
    echo
    printf '%s' "$OPENAI_KEY" | gcloud secrets create evolve-openai-api-key --replication-policy automatic --data-file=-
fi
if ! gcloud secrets describe evolve-token >/dev/null 2>&1; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(24), end="")' \
        | gcloud secrets create evolve-token --replication-policy automatic --data-file=-
fi
for NAME in evolve-openai-api-key evolve-token; do
    gcloud secrets add-iam-policy-binding "$NAME" --member "serviceAccount:$SA" \
        --role roles/secretmanager.secretAccessor --condition=None >/dev/null
done

if gcloud compute instances describe "$VM" --zone "$ZONE" >/dev/null 2>&1; then
    echo "虚拟机 $VM 已存在，跳过创建"
else
    gcloud compute instances create "$VM" \
        --zone "$ZONE" \
        --machine-type e2-micro \
        --image-family debian-12 --image-project debian-cloud \
        --boot-disk-size 30GB --boot-disk-type pd-standard \
        --service-account "$SA" --scopes cloud-platform \
        --tags evolve
fi

if ! gcloud compute firewall-rules describe evolve-web >/dev/null 2>&1; then
    gcloud compute firewall-rules create evolve-web \
        --allow tcp:80,tcp:443 --target-tags evolve \
        --description "Evolve: HTTP (证书验证) 和 HTTPS"
fi

# 把临时公网 IP 升级为静态 IP，这样虚拟机重启后地址不变
if ! gcloud compute addresses describe evolve-ip --region "$REGION" >/dev/null 2>&1; then
    IP=$(gcloud compute instances describe "$VM" --zone "$ZONE" \
        --format 'get(networkInterfaces[0].accessConfigs[0].natIP)')
    gcloud compute addresses create evolve-ip --addresses "$IP" --region "$REGION"
fi

echo
echo "完成。公网 IP：$(gcloud compute addresses describe evolve-ip --region "$REGION" --format 'get(address)')"
echo "下一步：./deploy/deploy.sh"
