# 校准脚本（不属于单元测试，运行较慢）

```powershell
# 配对分叉实验：大单冲击（平方根律）与挂单/撤单场景，结果写入 JSON
.venv\Scripts\python.exe tools\calib_impact.py sh600519 801,802,803,804 out_mt.json
.venv\Scripts\python.exe tools\calib_impact_report.py "out_*.json"

# 多日统计：日波动、日内振幅、成交量/日均量、五档深度、价差、参与者占比、监管案例
.venv\Scripts\python.exe tools\calib_stats.py sz000001,sh600519,sh600797 5 7
```
