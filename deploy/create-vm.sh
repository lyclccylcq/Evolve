#!/usr/bin/env bash
# 第一次部署前执行一次：在 Google Cloud 上创建虚拟机、防火墙和静态 IP。
# e2-micro + 30GB 标准磁盘 在 us-west1 / us-central1 / us-east1 属于免费档。
set -euo pipefail

VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
REGION="${ZONE%-*}"

gcloud services enable compute.googleapis.com

if gcloud compute instances describe "$VM" --zone "$ZONE" >/dev/null 2>&1; then
    echo "虚拟机 $VM 已存在，跳过创建"
else
    gcloud compute instances create "$VM" \
        --zone "$ZONE" \
        --machine-type e2-micro \
        --image-family debian-12 --image-project debian-cloud \
        --boot-disk-size 30GB --boot-disk-type pd-standard \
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
