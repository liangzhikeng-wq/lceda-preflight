PY ?= .venv/bin/python

.PHONY: test test-extract bench-rules venv

# 建虚拟环境（本机 pip 受限时用 system-site-packages 借系统的 pytest）
venv:
	python3 -m venv --system-site-packages .venv

# 全部离线单测（不需要 EDA 客户端）
test:
	$(PY) -m pytest -v -m "not live"

# 真客户端联机抽取（需本机装好并连通嘉立创EDA专业版；否则自动跳过）
test-extract:
	$(PY) -m pytest -v -m live

# 规则引擎耗时：demo555 + 合成 400 器件
bench-rules:
	$(PY) tests/bench_rules.py

# ---- 故障注入基准（A 包）----
bench-baseline:
	$(PY) -m bench.run_bench --save-baseline

bench-g1:
	@$(PY) -m bench.run_bench; a=$$?; $(PY) -m bench.run_bench --mode tempcopy; b=$$?; \
	if [ $$a -ge $$b ]; then exit $$a; else exit $$b; fi
