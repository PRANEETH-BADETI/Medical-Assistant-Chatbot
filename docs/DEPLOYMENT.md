# Private synthetic demo

Use a fresh Compose project and generated accounts and reports. The API, development mail inbox, and preview bind to loopback. The database and originals use named volumes. Keep those volumes and the environment file private.

## Run the built demo locally

1. Install Docker with Compose v2 and Node.js 22.12 or later. Copy `.env.example` to `.env`. Generate a distinct random hexadecimal value for each blank secret using Python 3.12 with `python -c "import secrets; print(secrets.token_hex(32))"`. Start with new database volumes so the initial PostgreSQL roles use those values.
2. Run the backend from the checkout root.

   ```sh
   docker compose up -d --build
   curl --fail http://127.0.0.1:8000/ready
   ```

3. Build and serve the local preview.

   ```sh
   cd client
   npm ci
   npm run build
   npm run preview
   ```

4. Open [the preview](http://127.0.0.1:4173). Register with a fresh example.com address, collect the code in [Mailpit](http://127.0.0.1:8025), then sign in. With Python available from the repository root, generate a synthetic report in a local temporary directory.

   ```sh
   python -c "from pathlib import Path; from tempfile import gettempdir; from server.tests.document_fixtures import report_pdf; p=Path(gettempdir())/'vitaai-synthetic.pdf'; p.write_bytes(report_pdf()); print(p)"
   ```

5. Upload the generated PDF. When it is ready, open the original, inspect its extracted result, and ask “What was my demo analyte value?” through **Ask about this report**. Confirm that the answer references page 1. Delete the report and reopen the conversation to see its removed-source state.
6. Stop the preview and run `docker compose stop` from the root. This preserves the database and original-file volumes.

## Serve a built client on an approved private host

Keep the Compose services bound to loopback on the host. Build the client and copy only `client/dist/` into the static document root. A reverse proxy can serve the static client and route relative API calls to FastAPI. This example uses Caddy on the same host and binds the demo to loopback. [Caddy reverse proxy and SPA patterns](https://caddyserver.com/docs/caddyfile/patterns).

```caddyfile
http://127.0.0.1:8080 {
    bind 127.0.0.1

    handle_path /api/* {
        reverse_proxy 127.0.0.1:8000
    }

    handle {
        root * /srv/vitaai/client
        try_files {path} /index.html
        file_server
    }
}
```

Set the document root to the directory containing the built `index.html`. Run `caddy validate --config /path/to/Caddyfile --adapter caddyfile` on the intended host. Verify that `/api/ready` returns ready, requesting `/records` serves the SPA, and a private API call without a bearer token returns 401. Use approved private access for remote viewing and keep Mailpit reachable only to the demo operator.

For a persistent environment, back up the database and originals together before applying migrations, and verify that a restore can recover both. Keep the migration role separate from the runtime role. The verified setup uses local Mailpit and the default evidence selector. Hosted mail, externally accessible routing, backup restoration, and this Caddy configuration require separate verification before use.
