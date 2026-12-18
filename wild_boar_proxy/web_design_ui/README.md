<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Web preview / Веб-демо

From the repository root, run the command below and open the [demo](http://127.0.0.1:8765/?source=fixture&state=healthy). It uses sample data.

Выполните команду в корне репозитория и откройте [демо](http://127.0.0.1:8765/?source=fixture&state=healthy) с тестовыми данными.

```sh
python3 -m http.server 8765 --bind 127.0.0.1 --directory wild_boar_proxy/web_design_ui
```
