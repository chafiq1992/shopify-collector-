# Local WhatsApp order screenshots

The WhatsApp web service owns the files. The existing WhatsApp state volume must persist across web releases. This setup requires both apps on the same Docker host. Keep the volume outside any public files mount.

1. Prepare the WhatsApp release with private screenshots enabled. Run `python -m scripts.index_order_screenshots` in its environment with the scripts directory mounted read-only. Inspect the dry-run totals. Run with `--apply` to create the private directory and hard-link earlier screenshot files on the same volume. Rerunning is safe. An existing different file stops the import.
2. Install `compose.screenshots.yaml` next to the current Collector Compose files and append it to the existing `COMPOSE_FILE` value. Confirm the volume name and subpath against the actual WhatsApp state volume. Never mount the entire volume. Recreate only the Collector web container and confirm the subpath mount is read-only. Preserve the current worker count and print ownership.
3. Check that signed-out requests to `/api/order-screenshots/{name}` receive 401. Use an authorized Collector session to test a local screenshot and a previous order. Confirm the image opens full size, with no external browser fetch or Google dependency for local files. Refresh previously open pages after rollout.
4. Monitor disk space and include the private directory in protected volume backups. The hard links reuse existing file data and cannot protect against disk loss. Keep original files until restore checks pass. No Shopify notes need editing.

Only original Google note links can fall back to the allowlisted historical bucket when absent locally. A missing local UUID never triggers cloud lookup. The endpoint requires the same staff login as Order Lookup. No bearer token is stored in links.
