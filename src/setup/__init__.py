def run_setup(*args, **kwargs):
    # imported late: `setup.node` is also read by a python that has none of her dependencies
    from src.setup.wizard import run_setup as wizard

    return wizard(*args, **kwargs)


__all__ = ["run_setup"]
