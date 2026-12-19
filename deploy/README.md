# 自托管

公开入口是 `https://weesai.com/substore/`。网页及管理 API 使用 Nginx Basic Auth，凭据仅保存在宿主 `/etc/sub-store/`。客户端使用网页「分享」生成的 `/substore/share/...?...` 链接，分享 token 可单独撤销，不需要网页密码。

使用步骤：在「订阅」添加原订阅，建立「组合订阅」并选择这些来源；需要 Clash/Mihomo 完整配置时在「文件」选择组合订阅和模板，然后点击该文件卡片的「复制客户端订阅」。流量和到期信息按每条原订阅查看，数据取决于上游提供的信息。共享订阅不转发日常代理流量。

文件、订阅卡片以及格式选择面板的复制按钮直接生成客户端可用的原生分享链接：优先复用当前有效、未加密且不按下载次数计数的分享；没有合适的分享时创建 10 年分享，可在「分享」页管理和撤销。若已有加密或按次数分享且无普通有效分享，则提示前往「分享」选择，避免改变原有约束。每次复制重新核对服务端记录，同一页面重复点击不会反复创建分享，分享读取失败时不会退回受登录保护的管理链接。订阅卡片默认折叠菜单时，先点省略号展开复制按钮。分享链接服务器地址保持默认留空即可，前端会使用 `https://weesai.com/substore`。

「文件」里 Mihomo 配置的复制结果包含节点、策略组和分流规则；「组合订阅」及其格式选择面板只输出节点。不同客户端需要不同格式时，从同一个组合订阅复制对应格式。后续新增来源时将它加入组合订阅，已有分享链接可以继续使用。

## 本机组合订阅的选路

在客户端更新原有的 Mihomo 文件订阅，在「节点选择」中切换。客户端可能记住上次手选的节点。只更新组合订阅的节点列表时，测速规则仍由客户端自己的配置决定。

- 在「节点选择」中选择来源，再展开对应的 `-Auto` 组。第一项是该来源的独立自动测速项，其余是可手动固定的节点。例如「RailgunX-Auto」的第一项为 `[RailgunX] Auto`。
- 默认使用「Ssone-Auto」的 `[Ssone] Auto`。自动测速排除标有高倍率、跳过证书校验的节点和流量公告。高倍率节点可手选，使用前请核对计费。
- 「RailgunX-Auto」的 `[RailgunX] Auto` 单独测速。该来源当前跳过代理服务器证书校验，请确认接受此风险后再选用。
- 「Weesai-Auto」的 `[Weesai] Auto` 在最多 100 个通过 Linux.do 匿名预检的公共出口中选择。客户端直接连接这些节点。预检只覆盖 TCP，不验证登录、UDP 或下载带宽。涉及敏感信息时请使用可信线路。
- 选择 `[Weesai] Server-Direct` 使用自建服务器出口，按 XHTTP → HY2 → WS 的顺序回退。也可以手选一种传输。`[Weesai] Relay` 保留原固定租约中转，单独选择才生效。
- 自动项按需每 300 秒检查一次 HTTPS 204，超时 4.5 秒，切换容差 0 毫秒。客户端按最近一次测速结果选取低延迟线路。需要保持出口时可手选具体节点，节点下架后需重新选择。

完整文件建议客户端每小时更新，实际周期由客户端决定。来源缺失时省略对应的空组。常规线路全部缺失时，默认选择为 `REJECT`，可手选剩余线路，或等来源恢复后刷新订阅并重新选择「Ssone-Auto」。

自建只接入原始 Weesai 订阅，组合直接引用它。下载缓存 120 秒。来源中的「正则重命名」先去掉已知旧前缀，将旧中转名归一为 Relay，最后统一加一次 `[Weesai]`。策略组由完整文件生成。组合和完整文件均含自建接入信息，持有分享链接的人可使用自建线路，注意限制分发范围。

调整本机订阅、组合与文件配置时，通过管理接口预览来源缺失的情况，再核对原分享的输出和分组。回退时一并恢复来源、组合与文件处理配置。替换来源后确认无其他引用再移除旧来源。无需重建分享或重启服务。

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

涉及运行的 `mine` 变更通过 CI 发布，纯文档变更不重发应用。定时器检查精确 CI 证据，切换前停服备份，切换后复验健康。手动检查与发布使用 [同一个更新入口](auto-update/README.md)。

## 前端与验证

前端来自固定的官方提交，并由 `scripts/frontend.py` 适配 `/substore/`、默认 API、流量加载和 PWA 范围。所有安装、类型检查、构建、镜像打包以及 Chromium 验收只在 GitHub-hosted Actions 运行。

CI 使用独立合成订阅验证逐源流量、组合下载、完整 Mihomo 文件、签名分享与错误 token，使用真实 Nginx 验证管理认证、子路径页面和静态资源。浏览器验收实际点击文件、订阅及格式面板的复制按钮，再以无认证请求检查下载，并覆盖分享复用、撤销后的重建与错误提示。不会读取生产订阅或凭据。

GitHub 发布证据使用与 Watchdeck 相同的 run-bound 草稿 Release ZIP，避免占用有限的 Actions artifact 存储。CI 公共辅助文件来源记录在 `ci-baseline.json`。宿主更新器下载经验证的原生运行包。
