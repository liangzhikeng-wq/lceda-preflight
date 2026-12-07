PY ?= .venv/bin/python

.PHONY: test test-extract bench-rules bench-baseline bench-g1 bench-sem-mock bench-sem bench-fix venv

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

# ---- G3 多厂商语义审查基准（P2）----
bench-sem-mock:
	$(PY) bench/semantic/validate_questions.py
	$(PY) bench/run_semantic_bench.py --models mock-good,mock-bad,mock-fab --out /tmp/lceda_preflight_sem_mock --offline

bench-sem:
	$(PY) bench/semantic/validate_questions.py
	$(PY) bench/run_semantic_bench.py --models claude,gemini,grok,codex,local:brain --out bench/results/sem-v030 --parallel-models 5 --parallel-questions 1 --timeout 180 --retries 2 --resume --check-gates
	$(PY) bench/make_benchmark_md.py --summary bench/results/sem-v030/summary.json --out BENCHMARK.md

# ---- G4 副本自动修复闭环真实客户端基准（P3）----
bench-fix:
	$(PY) bench/run_fix_bench.py --out bench/results/fix-v040 --report-md docs/FIX_BENCH_REPORT.md --check-gates
