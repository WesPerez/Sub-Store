# 自托管

公开入口是 `https://weesai.com/substore/`。网页及管理 API 使用 Nginx Basic Auth，凭据仅保存在宿主 `/etc/sub-store/`。客户端使用网页「分享」生成的 `/substore/share/...?...` 链接，分享 token 可单独撤销，不需要网页密码。

使用步骤：在「订阅」添加原订阅，建立「组合订阅」并选择这些来源；需要 Clash/Mihomo 完整配置时在「文件」选择组合订阅和模板，然后点击该文件卡片的「复制客户端订阅」。流量和到期信息按每条原订阅查看，数据取决于上游提供的信息。共享订阅不转发日常代理流量。

文件、订阅卡片以及格式选择面板的复制按钮直接生成客户端可用的原生分享链接：优先复用当前有效、未加密且不按下载次数计数的分享；没有合适的分享时创建 10 年分享，可在「分享」页管理和撤销。若已有加密或按次数分享且无普通有效分享，则提示前往「分享」选择，避免改变原有约束。每次复制重新核对服务端记录，同一页面重复点击不会反复创建分享，分享读取失败时不会退回受登录保护的管理链接。订阅卡片默认折叠菜单时，先点省略号展开复制按钮。分享链接服务器地址保持默认留空即可，前端会使用 `https://weesai.com/substore`。

「文件」里 Mihomo 配置的复制结果包含节点、策略组和分流规则；「组合订阅」及其格式选择面板只输出节点。不同客户端需要不同格式时，从同一个组合订阅复制对应格式。后续新增来源时将它加入组合订阅，已有分享链接可以继续使用。

## 下载资源

同一进程中，普通 GET 在缓存未命中、来源与请求设置完全一致时共用尚未结束的下载、预处理和缓存写入。最多登记 128 项，满时继续走原并发队列。成功和失败均移除登记。强制刷新、指定代理、自定义请求头、解密、跳过证书校验及自定义缓存各自处理。每个调用仍独立检查流量有效性，客户端分享撤销与访问控制不变。

## 运行布局

- `/root/sub-store-repo`：源码，`mine` 分支。
- `/opt/sub-store/current`：指向经 CI 验证的 `/opt/sub-store/releases/<完整 SHA>`，包含 `runtime.squashfs`、`image.json` 和 `SHA256SUMS`。
- `sub-store.service`：由 systemd 挂载运行包并监听 `127.0.0.1:13001`；运行环境来自 `/etc/sub-store/native.env`。
- `/var/lib/sub-store/data`：通过 systemd 绑定到 `/opt/app/data` 的应用数据，须保留为独立目录。
- `/etc/sub-store/htpasswd`：网页登录口令散列；`admin-credentials.json` 为首次交付凭据，root 专用。
- `/etc/sub-store/auto-update.json`：只含本机更新器配置，0600。
- `/var/lib/sub-store-auto-update`：更新证据、事务和最近一组恢复点；敏感状态按 root 专用权限存储。
- `/etc/nginx/snippets/substore.conf`：公网路由及管理认证，转发至原有回环地址。

规范源码目录为 `/root/sub-store-repo`。每次源码交付完成后应检出干净的 `mine`，并核对完整 SHA 与 `origin/mine` 及 GitHub 实时分支头相同；隔离候选工作树不代替此同步。

首次部署从同一通过的 GitHub-hosted CI 获取 `native-runtime`、`image-metadata` 和 `auto-update` 证据，核对完整源码 SHA、运行编号、镜像摘要及 `SHA256SUMS`。在 `/opt/sub-store/.deploy.lock` 下布置 `releases/<完整 SHA>` 及 `current`，安装对应提交的 `deploy/native/sub-store.service`。配置 `/etc/sub-store/native.env`，使应用仅监听回环地址。`/var/lib/sub-store/data` 须由 UID/GID `1000:1000` 持有。启用服务前创建 `/var/log/sub-store` 和 `/etc/sub-store/htpasswd`，使 Nginx worker 能读取认证文件。运行环境和口令保存在宿主私有文件。

再安装同一 CI 的自动更新器：

```sh
python3 -B deploy/auto-update/install.py --sha FULL_SHA --run-id RUN_ID --config /etc/sub-store/auto-update.json --enable
sub-store-auto-update check
sub-store-auto-update poll
```

后续推送 `mine` 会触发 CI。定时器检查精确 CI 证据，切换前停服备份，切换后复验健康。手动检查与发布使用 [同一个更新入口](auto-update/README.md)。

## 前端与验证

前端来自固定的官方提交，并由 `scripts/frontend.py` 适配 `/substore/`、默认 API、流量加载和 PWA 范围。所有安装、类型检查、构建、镜像打包以及 Chromium 验收只在 GitHub-hosted Actions 运行。

CI 使用独立合成订阅验证逐源流量、组合下载、完整 Mihomo 文件、签名分享与错误 token，使用真实 Nginx 验证管理认证、子路径页面和静态资源。浏览器验收实际点击文件、订阅及格式面板的复制按钮，再以无认证请求检查下载，并覆盖分享复用、撤销后的重建与错误提示。不会读取生产订阅或凭据。

GitHub 发布证据使用与 Watchdeck 相同的 run-bound 草稿 Release ZIP，避免占用有限的 Actions artifact 存储。CI 公共辅助文件来源记录在 `ci-baseline.json`。宿主更新器下载经验证的原生运行包。
