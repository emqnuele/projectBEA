"""`bea models`: which model is her mind, and the pools behind each role.

`use` is the one switch most people need: provider and model in one go. The
pools are for spreading load and surviving an outage: `provider:model` entries,
tried in turn, one list for her mind and one for the background work.
"""

from typing import Any, Dict, List

from src.commands import cmd_config, output
from src.commands.context import Context

PROVIDERS = ("openrouter", "openai", "groq", "google", "claude",
             "openai_compat", "anthropic_compat", "local")
ROLES = ("mind", "background")


class ModelProblem(ValueError):
    pass


def cmd_show(ctx: Context) -> int:
    view = ctx.public_config()
    provider = view.get("llm_provider", "")
    models = view.get("models") or {}
    data = {
        "provider": provider,
        "model": view.get(f"{provider}_model", ""),
        "mind": models.get("mind") or [],
        "background": models.get("background") or [],
        "reasoning": models.get("reasoning", "off"),
        "openrouter_sort": models.get("openrouter_sort", ""),
        "per_provider": {p: view.get(f"{p}_model", "") for p in PROVIDERS},
        "stt": {"provider": view.get("stt_provider"), "model": view.get("stt_model")},
        "tts": {"provider": view.get("tts_provider"), "voice": view.get("tts_voice")},
    }

    def draw(d: Dict[str, Any]):
        output.pairs([
            ("provider", d["provider"]),
            ("model", d["model"]),
            ("mind pool", d["mind"] or "(follows the provider)"),
            ("background pool", d["background"] or "(follows the provider)"),
            ("reasoning", d["reasoning"]),
            ("ears (stt)", f"{d['stt']['provider']} · {d['stt']['model']}"),
            ("voice (tts)", f"{d['tts']['provider']} · {d['tts']['voice']}"),
        ], title="Her models")

    output.emit(data, draw)
    return 0


def cmd_use(ctx: Context) -> int:
    provider = ctx.args.provider
    if provider not in PROVIDERS:
        raise ModelProblem(f"unknown provider '{provider}': one of {', '.join(PROVIDERS)}")
    changes: List = [(["llm_provider"], provider)]
    if ctx.args.model:
        changes.append(([f"{provider}_model"], ctx.args.model))
    report = cmd_config.apply_changes(ctx, changes)
    what = f"{provider}" + (f" · {ctx.args.model}" if ctx.args.model else "")
    output.emit(report, lambda r: cmd_config._report(r, f"Her mind is now {what}"))
    return 0


def cmd_pool(ctx: Context) -> int:
    role = ctx.args.role
    view = ctx.public_config()
    pool: List[str] = list((view.get("models") or {}).get(role) or [])
    if ctx.args.clear:
        pool = []
    for spec in ctx.args.add or []:
        if ":" not in spec:
            raise ModelProblem(f"'{spec}' needs to be provider:model, e.g. groq:openai/gpt-oss-20b")
        if spec.split(":", 1)[0] not in PROVIDERS:
            raise ModelProblem(f"unknown provider in '{spec}'")
        if spec not in pool:
            pool.append(spec)
    for spec in ctx.args.remove or []:
        if spec in pool:
            pool.remove(spec)
    if not (ctx.args.clear or ctx.args.add or ctx.args.remove):
        output.emit(pool, lambda p: output.bullets(p) if p else output.info(
            f"The {role} pool is empty: it follows the provider."))
        return 0
    report = cmd_config.apply_changes(ctx, [(["models", role], pool)])
    output.emit({**report, "pool": pool},
                lambda r: cmd_config._report(r, f"{role} pool: {', '.join(pool) or '(empty)'}"))
    return 0


def register(sub) -> None:
    p = sub.add_parser("models", help="Which model is her mind, and the fallback pools")
    p.set_defaults(func=cmd_show)
    cs = p.add_subparsers(dest="action", metavar="ACTION")
    cs.add_parser("show", help="Provider, model and pools").set_defaults(func=cmd_show)
    u = cs.add_parser("use", help="Switch her mind to a provider (and model)")
    u.add_argument("provider", choices=PROVIDERS, metavar="PROVIDER",
                   help=", ".join(PROVIDERS))
    u.add_argument("model", nargs="?")
    u.set_defaults(func=cmd_use)
    pl = cs.add_parser("pool", help="Show or change the mind/background pool")
    pl.add_argument("role", choices=ROLES)
    pl.add_argument("--add", nargs="+", metavar="PROVIDER:MODEL")
    pl.add_argument("--remove", nargs="+", metavar="PROVIDER:MODEL")
    pl.add_argument("--clear", action="store_true")
    pl.set_defaults(func=cmd_pool)
