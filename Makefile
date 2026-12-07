PY ?= .venv/bin/python

.PHONY: venv test test-offline test-extract test-edge bench-rules bench-baseline bench-g1 bench-sem-mock bench-sem bench-fix ci demo submission clean

# 建虚拟环境（纯标准库依赖，仅测试借系统 pytest）
venv:
	python3 -m venv --system-site-packages .venv
	$(PY) -m pip install -e . --no-build-isolation --no-deps

# 全部离线单测（不需要 EDA 客户端）
test:
	$(PY) -m pytest -v -m "not live"

test-offline: test

# 真客户端联机抽取与联机修复验证（需本机连通嘉立创EDA专业版 ≥4.1.118）
test-extract:
	$(PY) -m pytest -v -m live

# G5 边界与容错测试集（TC-05..TC-09 + 312 器件 scale300 耗时）
test-edge:
	$(PY) -m pytest -v tests/test_edge_g5.py tests/test_mcp.py

# 规则引擎耗时：demo555 + 合成 400 器件
bench-rules:
	$(PY) tests/bench_rules.py

# G1/G2 70 题故障注入基准
bench-baseline:
	$(PY) -m bench.run_bench --save-baseline

bench-g1:
	@$(PY) -m bench.run_bench; a=$$?; $(PY) -m bench.run_bench --mode tempcopy; b=$$?; \
	if [ $$a -ge $$b ]; then exit $$a; else exit $$b; fi

# G3 多厂商语义审查基准（Mock 离线快验 / 真机 5 厂商复现）
bench-sem-mock:
	$(PY) bench/semantic/validate_questions.py
	$(PY) bench/run_semantic_bench.py --models mock-good,mock-bad,mock-fab --out /tmp/lceda_preflight_sem_mock --offline

bench-sem:
	$(PY) bench/semantic/validate_questions.py
	$(PY) bench/run_semantic_bench.py --models claude,gemini,grok,codex,local:brain --out bench/results/sem-v030 --parallel-models 5 --parallel-questions 1 --timeout 180 --retries 2 --resume --check-gates
	$(PY) bench/make_benchmark_md.py --summary bench/results/sem-v030/summary.json --out BENCHMARK.md

# G4 副本自动修复闭环真实客户端基准（20 正常题 + 2 回滚题）
bench-fix:
	$(PY) bench/run_fix_bench.py --out bench/results/fix-v040 --report-md docs/FIX_BENCH_REPORT.md --check-gates

# 离线一键 CI（单测 + G5/G6 + 语义 Mock 链路）
ci: test test-edge bench-sem-mock

# 导出真机演示高清原理图 PNG
demo:
	$(PY) scripts/export_screens.py

# 生成自评分与官方参赛提交包并核对数字同源性
submission:
	$(PY) scripts/self_score.py
	$(PY) scripts/build_submission.py
	$(PY) scripts/check_submission_numbers.py

clean:
	rm -rf .pytest_cache /tmp/lceda_preflight_sem_mock
