"""规则耗时基准：demo555 + 一个合成的 ~300 器件电路。用法：make bench-rules"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "src")]

from irkit import cap, make_ir, part, res   # noqa: E402
from lceda_preflight.ir import load_project   # noqa: E402
from lceda_preflight.rules import run_rules   # noqa: E402


def synth(n=100):
    """n 组 (上拉电阻 + 去耦电容 + 储能电容) + 每组一颗 4 脚小 IC，共 4n 个器件。"""
    parts, nets = [], {"GND": [], "3V3": []}
    for i in range(n):
        r, c1, c2, u = "R%d" % i, "C%d" % i, "E%d" % i, "U%d" % i
        parts += [res(r, "10kΩ"), cap(c1, "100nF"), cap(c2, "10uF"),
                  part(u, ["1:VCC", "2:GND", "3:IO", "4:NC"], title="MCU%d" % i)]
        nets["3V3"] += [c1 + ".1", c2 + ".1", u + ".1", r + ".2"]
        nets["GND"] += [c1 + ".2", c2 + ".2", u + ".2"]
        nets["N%d" % i] = [r + ".1", u + ".3"]
    return make_ir(parts, nets)


def timeit(label, ir, reps=20):
    t = time.perf_counter()
    for _ in range(reps):
        f, ran = run_rules(ir)
    dt = (time.perf_counter() - t) / reps * 1000
    print("%-24s 器件 %-4d 规则 %d 条  每次 %.1f ms  findings %d" % (label, len(ir.components), len(ran), dt, len(f)))
    return dt


if __name__ == "__main__":
    demo = load_project(os.path.join(HERE, "..", "fixtures", "demo555", "demo555.eprj3"))
    timeit("demo555", demo)
    timeit("synthetic (4n=400 parts)", synth(100))
