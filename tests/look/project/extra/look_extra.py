"""Commands of a package, right and wrong ones."""


class Hello:
    help = "Say hello."

    def arguments(self, parser):
        parser.add_argument("--name", default="you")

    def run(self, args):
        print(f"hello, {args.name}")
        return 0


class Torn(Hello):
    help = "Fail."

    def run(self, args):
        raise RuntimeError("this command is broken")


hello, torn, wrong = Hello(), Torn(), object()
