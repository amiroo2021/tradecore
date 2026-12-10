# Architecture and ownership

Canonical models, deterministic ladder math, instruments, account row selection and report formatting are shared. The venue modules implement exchange behavior; external SDKs remain outside the wheel. The product desk chooses enabled agents and binds candle reads and credential policy. The Hyperliquid Spot ladder module is a helper, not a separate agent. Eligible installed implementation modules:

- `x_aftermath_agent`
- `x_apex_agent`
- `x_arcus_agent`
- `x_aster_agent`
- `x_azverse_agent`
- `x_azverse_agent_spot`
- `x_binance_agent`
- `x_bulk_agent`
- `x_edgex_agent`
- `x_hibachi_agent`
- `x_hyperliquid_agent`
- `x_hyperliquid_spot_agent`
- `x_lighter_agent`
- `x_nado_agent`
- `x_ondoperps_agent`
- `x_pacifica_agent`
- `x_perpl_agent`
- `x_phemex_agent`
- `x_qfex_agent`
- `x_raydium_agent`
- `x_reya_agent`
- `x_rise_agent`
- `x_vestmarkets_agent`
- `x_weex_agent`

Shared Telegram and HTTP registration code does not choose who may trade. Both browser surfaces use the wheel's hashed asset snapshots; never fall back to an unmeasured product copy. Classic binds direct execution only after a product grant. UniTrade frontends use only its authenticated backend. Never switch to a local submitter after a transport error. Products own endpoint selection, operation claims, signed artifacts, nonce authority, unresolved journals and epochs. A timeout is not proof that an operation was not sent.
