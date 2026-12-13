# Free Hosting Review (2026-12-13)

## Constraints

- The beta must remain at **0 KRW**. Do not enable paid compute, paid disks, paid databases, paid egress, or paid domains.
- Keep the current Docker + single-process SQLite architecture unless the user explicitly approves an architectural change.
- The user selects any domain name. The assistant must not buy, register, or choose a domain.
- No cloud account, payment method, VM, database, or DNS resource is created by this review.

## Provider comparison

| Provider | Relevant published free allowance | Persistence / runtime concern | Decision |
|---|---|---|---|
| Oracle Cloud Always Free | Always Free VM resources; Ampere A1 up to 2 OCPUs / 12 GB RAM and 200 GB total block volume | Requires card verification; may place a temporary authorization hold; idle compute may be reclaimed after 7 days below published CPU/network thresholds; capacity is not guaranteed | **Best technical fit only if the user explicitly accepts card verification and reclaim risk** |
| Google Cloud Free Tier | One e2-micro VM in selected US regions and 30 GB standard persistent disk | Only US regions; 1 GB monthly outbound transfer; signup requires payment method and a temporary authorization hold; free-trial account resources stop after trial unless upgraded | Not preferred |
| Render Free | Free Docker web service and 750 instance-hours/workspace | Sleeps after 15 minutes idle; may restart; persistent disks and workers require paid compute; free Postgres expires after 30 days | Not suitable for the current SQLite persistence requirement |
| Northflank Sandbox | Free sandbox, up to 2 services / 2 jobs / 1 database, always-on | Requires a valid payment method; persistent disks are separately billed; vendor says free sandbox is for testing/hobby use, not production | Not suitable under strict zero-cost and persistent-storage constraints |\n| alwaysdata Free | No credit card, no time limit; 1 GB SSD, 256 MB RAM, ¼ CPU, 3-day backups | Free plan is restricted to the provider's alwaysdata.net address; terms prohibit generic 24/7 services and require periodic admin login; resource ceiling is low for this FastAPI/SQLite application | Not selected unless alwaysdata confirms that this interactive ASGI application is permitted and it passes memory/uptime tests |

## Recommended decision path

1. **If card verification and a temporary authorization hold are acceptable:** evaluate Oracle Always Free in the user's chosen home region. Use only resources explicitly labeled Always Free, apply compartment quotas, attach persistent block storage, and do not upgrade to Pay As You Go. A1 capacity is unavailable in South Korea North (Chuncheon); region availability must be checked in the user's account before deployment.
2. **If any payment-method verification or temporary authorization hold is unacceptable:** alwaysdata is a no-card candidate, but its free-plan service restrictions and 256 MB RAM limit make it unsuitable unless the provider confirms that this interactive ASGI game backend is permitted and a load test succeeds. Otherwise, use hardware the user already owns with a persistent local volume; availability then depends on that device and network staying online.
3. Render's free tier can be used for temporary demos only, not as the beta's authoritative save host.

## Official references

- Oracle Free Tier FAQ: https://www.oracle.com/cloud/free/faq/
- Oracle Always Free resources and reclaim policy: https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
- Google Cloud Free Tier: https://docs.cloud.google.com/free/docs/free-cloud-features
- Render Docker hosting: https://render.com/hosting/docker
- Northflank pricing: https://northflank.com/pricing\n- alwaysdata Free plan limits: https://help.alwaysdata.com/en/docs/admin-billing/billing/public-cloud-prices/\n- alwaysdata free-plan restrictions: https://help.alwaysdata.com/en/docs/admin-billing/profile/suspension/\n- alwaysdata ASGI deployment: https://help.alwaysdata.com/en/docs/web-hosting/languages/python/configuration/

## Current blocker

External deployment remains blocked pending the user's explicit hosting choice and (if using a cloud provider) their own account setup. Domain selection also remains the user's decision. Until a provider is selected and the deployed instance passes persistent-volume restart, backup/restore, TLS, and external health checks, keep `playable_beta=false`.
