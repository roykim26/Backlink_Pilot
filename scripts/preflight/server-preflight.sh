#!/usr/bin/env bash
# BacklinkPilot V1.0 - 服务器只读预检脚本（Sprint 0）
# 设计原则：只读！不修改任何配置、不重启任何服务、不安装软件、不开放端口、不输出 .env/密钥内容。
# 用法：bash server-preflight.sh            （建议在阿里云服务器上以 root 或可读 docker 的用户执行）
# 输出：标准输出。可重定向保存：bash server-preflight.sh > server-preflight-$(date +%F).txt 2>&1
set -u
LC_ALL=C.UTF-8

hr() { printf '\n===== %s =====\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }

hr '0. 元信息'
echo "check_time_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "check_time_local=$(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "hostname=$(hostname)"
echo "whoami=$(whoami)"

hr '1. 操作系统与内核'
if [ -r /etc/os-release ]; then grep -E '^(NAME|VERSION|ID|VERSION_ID|PRETTY_NAME)=' /etc/os-release; fi
uname -a
echo "uptime: $(uptime)"
if have timedatectl; then timedatectl 2>/dev/null | sed -n '1,6p'; fi

hr '2. CPU / 内存 / 交换区'
echo "nproc=$(nproc 2>/dev/null || echo unknown)"
if have lscpu; then lscpu | grep -E 'Model name|^CPU\(s\)|Thread|Core|Socket' ; fi
free -m 2>/dev/null || cat /proc/meminfo | head -6
echo '--- swap'; swapon --show 2>/dev/null || cat /proc/swaps
echo "vm.swappiness=$(cat /proc/sys/vm/swappiness 2>/dev/null || echo unknown)"
echo '--- top processes by RSS'; ps aux --sort=-rss 2>/dev/null | head -12

hr '3. 磁盘与 inode'
df -hT 2>/dev/null | grep -v tmpfs
echo '--- inode'; df -i 2>/dev/null | grep -v tmpfs | head -10
echo '--- /opt'; ls -la /opt 2>/dev/null
if have docker; then echo '--- docker system df'; docker system df 2>/dev/null; fi

hr '4. Docker 环境'
if have docker; then
  docker --version 2>&1
  docker compose version 2>&1
  echo "docker.service=$(systemctl is-active docker 2>&1)"
  echo '--- containers (all)'; docker ps -a --format '{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}' 2>&1
  echo '--- compose labels'
  for n in $(docker ps -a --format '{{.Names}}' 2>/dev/null); do
    docker inspect "$n" --format '{{.Name}} project={{index .Config.Labels "com.docker.compose.project"}} workdir={{index .Config.Labels "com.docker.compose.project.working_dir"}} service={{index .Config.Labels "com.docker.compose.service"}} mem_limit={{.HostConfig.Memory}} nano_cpus={{.HostConfig.NanoCpus}} restart={{.HostConfig.RestartPolicy.Name}}' 2>/dev/null
  done
  echo '--- docker stats (no-stream)'; docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}' 2>&1
  echo '--- networks'; docker network ls 2>&1
  echo '--- volumes'; docker volume ls 2>&1
else echo 'docker: NOT INSTALLED'; fi

hr '5. 端口占用'
if have ss; then ss -lntp 2>/dev/null; elif have netstat; then netstat -lntp 2>/dev/null; else echo 'no ss/netstat'; fi
echo '--- BacklinkPilot 候选端口（仅检查，不占用）'
for p in 8100 8101 8102 8103 8104 8105; do
  if have ss && ss -lnt 2>/dev/null | grep -qE ":$p[[:space:]]"; then echo "$p IN_USE"; else echo "$p free"; fi
done

hr '6. Web 服务 / 反向代理现状'
echo "nginx_bin=$(command -v nginx 2>/dev/null || echo 'NOT FOUND')"
echo "baota_panel=$( [ -d /www/server/panel ] && echo present || echo 'NOT FOUND' )"
echo "baota_cli=$(command -v bt 2>/dev/null || echo 'NOT FOUND')"
echo "nginx.service=$(systemctl is-active nginx 2>&1)"
ps aux 2>/dev/null | grep -E 'nginx|caddy|apache|httpd' | grep -v grep | head -20
echo '--- caddy containers'
for n in $(docker ps --format '{{.Names}}' 2>/dev/null); do
  img=$(docker inspect "$n" --format '{{.Config.Image}}' 2>/dev/null)
  case "$img" in *caddy*) echo "--- $n image=$img"; docker exec "$n" sh -c 'cat /etc/caddy/Caddyfile 2>/dev/null' | grep -nE '^[[:alnum:].-]+\{|reverse_proxy|redir|handle_path|handle ' | head -80 ;; esac
done

hr '7. 防火墙 / 定时任务 / 备份'
if have firewall-cmd; then echo "firewalld=$(firewall-cmd --state 2>&1)"; fi
if have ufw; then echo '--- ufw'; ufw status 2>&1 | head -5; fi
if have iptables; then echo '--- iptables INPUT'; iptables -L INPUT -n 2>&1 | head -15; fi
echo '--- root crontab（只列命令，不含变量/密钥）'; crontab -l 2>&1 | grep -vE '^\s*(#|$)' | head -40
echo '--- /var/backups'; ls -lah /var/backups 2>&1 | tail -12

hr '8. 出站连通性（只做 HEAD/GET，不改状态）'
if have curl; then
  for u in https://api.deepseek.com/ https://registry-1.docker.io/v2/ https://github.com/ https://api.search.brave.com/; do
    curl -sS -o /dev/null -w "$u -> http=%{http_code} time=%{time_total}s\n" --max-time 10 "$u" 2>&1 || true
  done
  echo '--- DNS'; getent hosts api.deepseek.com 2>/dev/null | head -2
else echo 'curl NOT FOUND'; fi

hr '9. 目标目录检查（只读）'
for d in /opt/backlinkpilot /var/backups; do if [ -e "$d" ]; then echo "$d exists: $(ls -ld "$d")"; else echo "$d not exists"; fi; done

hr '10. 完成'
echo 'READ-ONLY PREFLIGHT DONE - no changes were made'