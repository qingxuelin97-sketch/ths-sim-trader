import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertOctagon,
  Plus,
  RefreshCw,
  Scale,
  ShieldCheck,
  ShieldAlert,
  Trash2,
  UserCheck,
  X,
} from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  AbnormalMonitorResponse,
  CircuitBreakerStatusResponse,
  MarginStatusResponse,
  ShortBookResponse,
  SubAccountsListResponse,
  SurveillanceStatusResponse,
} from '../types';

type SubTab = 'surveillance' | 'margin' | 'accounts';

interface Props {
  symbol: string;
  stockName: string;
  lastPrice: number;
  marginCrowdingScore?: number;
  marginCrowdingLabel?: string;
  onAccountChanged: () => void;
  onOpenProLab: (tab: 'kline-audit' | 'realism' | 'radar' | 'risk' | 'replay' | 'quant') => void;
  onNotify: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onClose?: () => void;
}

const ENFORCEMENT_STYLE: Record<string, { color: string; bg: string }> = {
  NORMAL: { color: '#009c67', bg: '#e6f7ee' },
  VERBAL_WARNING: { color: '#d46b08', bg: '#fff7e6' },
  WRITTEN_WARNING: { color: '#fa541c', bg: '#fff2e8' },
  SYMBOL_RESTRICTED: { color: '#cf1322', bg: '#fff1f0' },
  ACCOUNT_RESTRICTED: { color: '#820014', bg: '#ffccc7' },
};

export const SurveillanceDrawer: React.FC<Props> = ({
  symbol,
  stockName,
  lastPrice,
  marginCrowdingScore = 0,
  marginCrowdingLabel = '正常',
  onAccountChanged,
  onOpenProLab,
  onNotify,
  onClose,
}) => {
  const [subTab, setSubTab] = useState<SubTab>('surveillance');
  const [surv, setSurv] = useState<SurveillanceStatusResponse | null>(null);
  const [margin, setMargin] = useState<MarginStatusResponse | null>(null);
  const [shorts, setShorts] = useState<ShortBookResponse | null>(null);
  const [subAccounts, setSubAccounts] = useState<SubAccountsListResponse | null>(null);
  const [breaker, setBreaker] = useState<CircuitBreakerStatusResponse | null>(null);
  const [abnormal, setAbnormal] = useState<AbnormalMonitorResponse | null>(null);
  const [loading, setLoading] = useState(false);

  // Short-sell / Repay / Create sub-account / Circuit-breaker form states
  const [shortQty, setShortQty] = useState('1000');
  const [repayAmt, setRepayAmt] = useState('100000');
  const [newAccId, setNewAccId] = useState('');
  const [newAccLabel, setNewAccLabel] = useState('');
  const [newAccCash, setNewAccCash] = useState('1000000');
  const [newAccMargin, setNewAccMargin] = useState(false);
  const [rankByPnl, setRankByPnl] = useState(true);
  const [cbMaxDdStr, setCbMaxDdStr] = useState('10');
  const [cbMaxDayStr, setCbMaxDayStr] = useState('5');
  const [cbMaxFreqStr, setCbMaxFreqStr] = useState('40');
  const [cbDirty, setCbDirty] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      if (subTab === 'surveillance') {
        const [s, cb, ab] = await Promise.all([
          api.getSurveillance(),
          api.getCircuitBreaker(),
          api.getAbnormalMonitor(symbol).catch(() => null),
        ]);
        setSurv(s);
        setBreaker(cb);
        setAbnormal(ab);
      } else if (subTab === 'margin') {
        const [m, sh] = await Promise.all([api.getMarginStatus(), api.getShortPositions()]);
        setMargin(m);
        setShorts(sh);
      } else {
        const [accs, cb] = await Promise.all([
          rankByPnl ? api.getSubAccountsLeaderboard() : api.listSubAccounts(),
          api.getCircuitBreaker(),
        ]);
        setSubAccounts(accs);
        setBreaker(cb);
        if (!cbDirty) {
          setCbMaxDdStr(String(cb.max_drawdown_pct));
          setCbMaxDayStr(String(cb.max_daily_loss_pct));
          setCbMaxFreqStr(String(cb.max_orders_per_minute));
        }
      }
    } catch {
      // silent refresh error
    } finally {
      setLoading(false);
    }
  }, [subTab, symbol, rankByPnl, cbDirty]);

  useEffect(() => {
    loadData();
    const timer = setInterval(loadData, 4000);
    return () => clearInterval(timer);
  }, [loadData]);

  const handleUpdateSurv = async (patch: Parameters<typeof api.configureSurveillance>[0], msg: string) => {
    try {
      const res = await api.configureSurveillance(patch);
      setSurv(res);
      onNotify(msg, 'ok');
    } catch (e: any) {
      onNotify(`监管配置失败：${e?.message || e}`, 'err');
    }
  };

  const handleToggleMargin = async (enabled: boolean, lev = margin?.max_leverage || 2.0) => {
    try {
      const res = await api.configureMargin(enabled, lev);
      setMargin(res);
      onAccountChanged();
      onNotify(enabled ? `已开通两融账户（最高 ${lev}x 杠杆）` : '已关闭两融模式', 'ok');
    } catch (e: any) {
      onNotify(`两融配置失败：${e?.message || e}`, 'err');
    }
  };

  const isStarSym = symbol.startsWith('sh688') || symbol.startsWith('sh689');
  const isStSym = stockName.toUpperCase().includes('ST');

  useEffect(() => {
    if (isStarSym) {
      setShortQty((prev) => {
        const n = parseInt(prev, 10) || 0;
        return n < 200 ? '200' : prev;
      });
    }
  }, [symbol, isStarSym]);

  const handleShortSell = async () => {
    const minQ = isStarSym ? 200 : 100;
    const qty = Math.max(minQ, parseInt(shortQty, 10) || 0);
    if (isStSym) {
      onNotify(`${stockName} 为风险警示(ST/*ST)标的，按交易所规则禁止融券卖出`, 'err');
      return;
    }
    try {
      const res = await api.shortSell(symbol, qty);
      onNotify(res.message || `融券卖出 ${stockName} ${qty} 股已执行`, 'ok');
      onAccountChanged();
      await loadData();
    } catch (e: any) {
      onNotify(`融券卖出失败：${e?.message || e}`, 'err');
    }
  };

  const handleCover = async (sym: string, qty: number) => {
    try {
      const res = await api.buyToCover(sym, qty);
      onNotify(res.message || `买券还券 ${sym} ${qty} 股已完成`, 'ok');
      onAccountChanged();
      await loadData();
    } catch (e: any) {
      onNotify(`买券还券失败：${e?.message || e}`, 'err');
    }
  };

  const handleRepay = async (overrideAmt?: number) => {
    const amt = overrideAmt !== undefined ? overrideAmt : (parseFloat(repayAmt) || 0);
    if (amt <= 0) return;
    try {
      const res = await api.repayMarginDebt(amt);
      setMargin(res);
      onAccountChanged();
      onNotify(`已偿还融资负债 ¥${fmtMoney(amt)}`, 'ok');
    } catch (e: any) {
      onNotify(`还债失败：${e?.message || e}`, 'err');
    }
  };

  const handleCreateAccount = async () => {
    const id = newAccId.trim() || `acct_${Date.now().toString().slice(-4)}`;
    const lbl = newAccLabel.trim() || id;
    const cash = Math.max(10000, parseFloat(newAccCash) || 1000000);
    try {
      await api.createSubAccount(id, lbl, cash, newAccMargin);
      const fresh = rankByPnl ? await api.getSubAccountsLeaderboard() : await api.listSubAccounts();
      setSubAccounts(fresh);
      setNewAccId('');
      setNewAccLabel('');
      onNotify(`已创建隔离子账户【${lbl}】本金 ${fmtMoney(cash)}${newAccMargin ? '（含两融权限）' : ''}`, 'ok');
    } catch (e: any) {
      onNotify(`创建账户失败：${e?.message || e}`, 'err');
    }
  };

  const handleDeleteAccount = async (id: string, lbl: string) => {
    try {
      await api.deleteSubAccount(id);
      const fresh = rankByPnl ? await api.getSubAccountsLeaderboard() : await api.listSubAccounts();
      setSubAccounts(fresh);
      onNotify(`已删除隔离子账户【${lbl}】`, 'ok');
    } catch (e: any) {
      onNotify(`删除账户失败：${e?.message || e}`, 'err');
    }
  };

  const handleSaveBreaker = async (patch?: Parameters<typeof api.configureCircuitBreaker>[0], toastMsg?: string) => {
    try {
      const payload = patch || {
        max_drawdown_pct: Math.max(0.5, Math.min(80, parseFloat(cbMaxDdStr) || 10)),
        max_daily_loss_pct: Math.max(0.5, Math.min(50, parseFloat(cbMaxDayStr) || 5)),
        max_orders_per_minute: Math.max(2, Math.min(500, parseInt(cbMaxFreqStr, 10) || 40)),
      };
      const res = await api.configureCircuitBreaker(payload);
      setBreaker(res);
      setCbMaxDdStr(String(res.max_drawdown_pct));
      setCbMaxDayStr(String(res.max_daily_loss_pct));
      setCbMaxFreqStr(String(res.max_orders_per_minute));
      setCbDirty(false);
      onNotify(
        toastMsg || `已更新机构硬熔断护栏（回撤≤${res.max_drawdown_pct}% / 日亏≤${res.max_daily_loss_pct}% / 限频≤${res.max_orders_per_minute}笔/分）`,
        'ok',
      );
    } catch (e: any) {
      onNotify(`熔断配置失败：${e?.message || e}`, 'err');
    }
  };

  const handleActivateAccount = async (id: string) => {
    try {
      const res = await api.activateSubAccount(id);
      setSubAccounts(res);
      onAccountChanged();
      onNotify(`已切换活跃交易账户为【${id}】`, 'ok');
    } catch (e: any) {
      onNotify(`切换账户失败：${e?.message || e}`, 'err');
    }
  };

  const handleKillSwitch = async (active: boolean) => {
    try {
      const res = await api.configureCircuitBreaker({ kill_switch_active: active, reset_trip: !active });
      setBreaker(res);
      onNotify(active ? '🚨 全局 Kill-Switch 熔断已激活（禁止一切下单并撤单）' : '✅ 已解除全局 Kill-Switch 熔断', active ? 'warn' : 'ok');
    } catch (e: any) {
      onNotify(`熔断操作失败：${e?.message || e}`, 'err');
    }
  };

  const enfStyle = ENFORCEMENT_STYLE[surv?.enforcement_level || 'NORMAL'] || ENFORCEMENT_STYLE.NORMAL;

  return (
    <aside className="right-drawer">
      <div className="drawer-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {surv && surv.risk_score >= 30 ? (
            <ShieldAlert size={15} color="#ff2436" />
          ) : (
            <ShieldCheck size={15} color="#009c67" />
          )}
          <span className="drawer-title">监管 · 两融 · 账户</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button
            className="ctrl-btn"
            style={{ height: 22, padding: '0 6px', fontSize: 11 }}
            onClick={loadData}
            title="刷新监管与账户状态"
          >
            <RefreshCw size={11} className={loading ? 'spin' : ''} />
          </button>
          {onClose && (
            <button className="drawer-close-btn" onClick={onClose} title="收起侧栏">
              <X size={16} />
            </button>
          )}
        </div>
      </div>

      {/* Sub-Tabs */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', borderBottom: '1px solid #f0f0f0', background: '#fafafa' }}>
        {[
          { id: 'surveillance' as SubTab, label: '操盘监管' },
          { id: 'margin' as SubTab, label: '两融/做空' },
          { id: 'accounts' as SubTab, label: '多账户/熔断' },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setSubTab(t.id)}
            style={{
              height: 32,
              border: 'none',
              borderBottom: subTab === t.id ? '2px solid #ff2436' : '2px solid transparent',
              background: subTab === t.id ? '#fff' : 'transparent',
              color: subTab === t.id ? '#ff2436' : '#555',
              fontWeight: subTab === t.id ? 700 : 500,
              fontSize: 12,
              cursor: 'pointer',
            }}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div style={{ flex: 1, overflowY: 'auto', paddingBottom: 14 }}>
        {/* ==================== SUB-TAB 1: EXCHANGE SURVEILLANCE ==================== */}
        {subTab === 'surveillance' && surv && (
          <>
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <b style={{ fontSize: 13 }}>沪深交易所操盘监控</b>
                <span
                  style={{
                    padding: '2px 8px',
                    borderRadius: 4,
                    fontSize: 11.5,
                    fontWeight: 700,
                    color: enfStyle.color,
                    background: enfStyle.bg,
                  }}
                >
                  {surv.enforcement_label}
                </span>
              </div>

              {/* Risk Score Gauge with 4-Tier Exchange Sanction Threshold Markers */}
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 4 }} className="mono">
                <span>异常风险分</span>
                <b className={surv.risk_score >= 50 ? 'up' : surv.risk_score >= 25 ? 'gold' : 'down'}>
                  {surv.risk_score.toFixed(1)} / 100
                </b>
              </div>
              <div style={{ position: 'relative', height: 9, background: '#f0f0f0', borderRadius: 4, overflow: 'hidden', marginBottom: 3 }}>
                <div
                  style={{
                    width: `${Math.min(100, surv.risk_score)}%`,
                    height: '100%',
                    background: surv.risk_score >= 75 ? '#cf1322' : surv.risk_score >= 50 ? '#fa541c' : surv.risk_score >= 25 ? '#fa8c16' : '#009c67',
                    transition: 'width 0.25s',
                  }}
                />
                {[25, 50, 75, 95].map((mk) => (
                  <div
                    key={mk}
                    style={{
                      position: 'absolute',
                      left: `${mk}%`,
                      top: 0,
                      bottom: 0,
                      width: 1,
                      background: 'rgba(255,255,255,0.85)',
                    }}
                    title={`监管处罚门槛：${mk}分`}
                  />
                ))}
              </div>
              <div
                className="mono muted"
                style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9.5, marginBottom: 8 }}
              >
                <span>0正常</span>
                <span style={{ color: surv.risk_score >= 25 ? '#d46b08' : undefined }}>25口头</span>
                <span style={{ color: surv.risk_score >= 50 ? '#fa541c' : undefined }}>50书面</span>
                <span style={{ color: surv.risk_score >= 75 ? '#cf1322' : undefined }}>75停买</span>
                <span style={{ color: surv.risk_score >= 95 ? '#820014' : undefined }}>95稽查</span>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, fontSize: 11.5, marginBottom: 8 }} className="mono">
                <div style={{ background: '#f8f9fb', padding: '4px 7px', borderRadius: 4 }}>
                  近60s 报单：<b>{surv.orders_last_60s}</b>
                </div>
                <div style={{ background: '#f8f9fb', padding: '4px 7px', borderRadius: 4 }}>
                  近60s 撤单：<b>{surv.cancels_last_60s}</b>
                </div>
              </div>

              <div style={{ display: 'flex', flexDirection: 'column', gap: 5, fontSize: 12 }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={surv.enabled}
                    onChange={(e) => handleUpdateSurv({ enabled: e.target.checked }, e.target.checked ? '已开启交易所异常交易监控' : '已关闭交易所异常监控')}
                  />
                  启用沪深交易所实时异常交易监控
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={surv.enforcement_enabled}
                    onChange={(e) => handleUpdateSurv({ enforcement_enabled: e.target.checked }, e.target.checked ? '已开启4级递进限制处罚' : '已设为仅警告不拦截')}
                  />
                  启用四级递进处罚（口头→书面→限制买入→暂停）
                </label>
                <label style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={surv.strict_mode}
                    onChange={(e) => handleUpdateSurv({ strict_mode: e.target.checked }, e.target.checked ? '已开启严打监管模式' : '已切换为标准监管模式')}
                  />
                  严打模式（更低拉抬/闪撤阈值）
                </label>
              </div>

              <div style={{ display: 'flex', gap: 6, marginTop: 10 }}>
                <button
                  className="ctrl-btn danger"
                  style={{ flex: 1, justifyContent: 'center', height: 28, fontSize: 11.5 }}
                  onClick={() => handleUpdateSurv({ acknowledge_and_reset: true }, '已提交合规整改承诺，风险分清零并解除限制')}
                >
                  合规整改清零
                </button>
                <button
                  className="ctrl-btn"
                  style={{ flex: 1, justifyContent: 'center', height: 28, fontSize: 11.5 }}
                  onClick={() => onOpenProLab('risk')}
                >
                  监管/压测大屏 →
                </button>
              </div>
            </div>

            {/* 7-Rule SSE/SZSE Live Surveillance Threshold Matrix */}
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <b style={{ fontSize: 12.5 }}>🛡️ 沪深交易所 7 大异常操盘红线</b>
                <span
                  className="tag-mini"
                  style={{
                    background: surv.strict_mode ? '#fff1f0' : '#f0f5ff',
                    color: surv.strict_mode ? '#cf1322' : '#1d39c4',
                    fontWeight: 700,
                  }}
                >
                  {surv.strict_mode ? '严打阈值' : '标准阈值'}
                </span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {[
                  { code: 'PULL_UP_DUMP', label: '拉抬打压股价', rule: surv.strict_mode ? '扫穿≥3档或单笔拉砸≥1.2%' : '扫穿≥4档或连续拉砸≥2.0%' },
                  { code: 'SPOOFING_CANCEL', label: '虚假申报/闪撤幌骗', rule: surv.strict_mode ? '大额挂单≤10s撤单' : '大额压托单≤15s频繁撤单' },
                  { code: 'LIMIT_SEAL_CANCEL', label: '涨跌停板撤封单', rule: '涨跌停价大额排板后撤销诱多/诱空' },
                  { code: 'HIGH_FREQ_STORM', label: '高频异常报撤风暴', rule: surv.strict_mode ? '60s报单≥12笔或高撤单率' : '60s报单≥18笔或高频闪撤' },
                  { code: 'TAIL_MANIPULATION', label: '尾盘拉抬/打压收盘', rule: '14:50-15:00 大额主动扫单影响收盘价' },
                  { code: 'SELF_TRADE_WASH', label: '自买自卖疑似对倒', rule: '同账户反向自成交触发 STP 拦截' },
                  { code: 'DOMINANT_FLOW', label: '盘中大比例控盘成交', rule: '单股成交占比过高疑似坐庄操控' },
                ].map((item) => {
                  const hits = surv.rule_hit_counts?.[item.code] ?? surv.recent_violations.filter((v) => v.rule_code === item.code).length;
                  return (
                    <div
                      key={item.code}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 6,
                        padding: '4px 7px',
                        borderRadius: 4,
                        background: hits > 0 ? '#fff2f0' : '#f8f9fb',
                        border: `1px solid ${hits > 0 ? '#ffccc7' : '#edf0f5'}`,
                        fontSize: 10.5,
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ fontWeight: 700, color: hits > 0 ? '#cf1322' : '#262626' }}>{item.label}</div>
                        <div className="muted" style={{ fontSize: 9.5, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={item.rule}>
                          {item.rule}
                        </div>
                      </div>
                      <span
                        className="mono"
                        style={{
                          flexShrink: 0,
                          padding: '1px 6px',
                          borderRadius: 8,
                          fontSize: 10,
                          fontWeight: 700,
                          background: hits > 0 ? '#cf1322' : '#e6f7ee',
                          color: hits > 0 ? '#ffffff' : '#007a50',
                        }}
                      >
                        {hits > 0 ? `触警 ${hits}次` : '合规'}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            {abnormal && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>🚨 {abnormal.name} 交易所异动红线</b>
                  <span
                    className="tag-mini"
                    style={{
                      background:
                        abnormal.status === 'NORMAL'
                          ? '#e6f7ee'
                          : abnormal.status === 'APPROACHING_ABNORMAL'
                            ? '#fff7e6'
                            : '#fff1f0',
                      color:
                        abnormal.status === 'NORMAL'
                          ? '#009c67'
                          : abnormal.status === 'APPROACHING_ABNORMAL'
                            ? '#d46b08'
                            : '#cf1322',
                      fontWeight: 700,
                    }}
                  >
                    {abnormal.status === 'NORMAL'
                      ? '正常'
                      : abnormal.status === 'APPROACHING_ABNORMAL'
                        ? '临近异动'
                        : abnormal.status === 'ABNORMAL_TRIGGERED'
                          ? '已触异动'
                          : '严重异动警告'}
                  </span>
                </div>
                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 5, fontSize: 10.5, marginBottom: 6 }}>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">3日偏离(±{abnormal.rule_3d_threshold_pct}%)</div>
                    <b className={Math.abs(abnormal.deviation_3d_pct) >= abnormal.rule_3d_threshold_pct * 0.75 ? 'up' : ''}>
                      {abnormal.deviation_3d_pct >= 0 ? '+' : ''}{abnormal.deviation_3d_pct.toFixed(1)}%
                    </b>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">10日偏离(+{abnormal.rule_10d_threshold_pct}%)</div>
                    <b>{abnormal.deviation_10d_pct >= 0 ? '+' : ''}{abnormal.deviation_10d_pct.toFixed(1)}%</b>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">30日偏离(+{abnormal.rule_30d_threshold_pct}%)</div>
                    <b>{abnormal.deviation_30d_pct >= 0 ? '+' : ''}{abnormal.deviation_30d_pct.toFixed(1)}%</b>
                  </div>
                </div>
                <div className="mono" style={{ fontSize: 11, display: 'flex', justifyContent: 'space-between', color: '#555', marginBottom: 4 }}>
                  <span>次日触异动价 <b className="up">¥{fmtNum(abnormal.next_day_abnormal_trigger_price)}</b></span>
                  <span>严重异动价 <b className="up">¥{fmtNum(abnormal.next_day_severe_trigger_price)}</b></span>
                </div>
                <div className="muted" style={{ fontSize: 10.5 }}>{abnormal.warning_summary}</div>
              </div>
            )}

            <div className="money-card">
              <b style={{ fontSize: 12.5, display: 'block', marginBottom: 6 }}>
                近期触发监管记录 ({surv.recent_violations.length} / 累计 {surv.total_violations_count ?? surv.recent_violations.length})
              </b>
              {surv.recent_violations.length === 0 ? (
                <div className="muted" style={{ fontSize: 11.5, padding: '8px 0' }}>
                  当前无异常交易记录。触发拉抬打压、大额闪撤幌骗、涨停板撤封单、尾盘拉升或对倒时将实时入账并递进处罚。
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {surv.recent_violations.slice(0, 12).map((v) => (
                    <div
                      key={v.event_id}
                      style={{
                        padding: '6px 8px',
                        borderRadius: 5,
                        background: '#fffaf9',
                        border: '1px solid #ffccc7',
                        fontSize: 11,
                        lineHeight: 1.45,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontWeight: 700 }}>
                        <span className="up">{v.rule_cn} ({v.name})</span>
                        <span className="mono muted">{v.time_str}</span>
                      </div>
                      <div style={{ color: '#444', marginTop: 2 }}>{v.detail}</div>
                      <div style={{ color: '#cf1322', marginTop: 2 }}>处置：{v.action_taken} (+{v.points_added}分)</div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}

        {/* ==================== SUB-TAB 2: MARGIN & SHORT SELLING ==================== */}
        {subTab === 'margin' && margin && (
          <>
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <b style={{ fontSize: 13 }}>A 股融资融券账户</b>
                <label style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 12, cursor: 'pointer', fontWeight: 700 }}>
                  <input
                    type="checkbox"
                    checked={margin.margin_enabled}
                    onChange={(e) => handleToggleMargin(e.target.checked)}
                  />
                  {margin.margin_enabled ? '已开通' : '未开通'}
                </label>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, fontSize: 11.5 }} className="mono">
                <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                  <div className="muted" style={{ fontSize: 10.5 }}>维持担保比例</div>
                  <b className={margin.risk_status === 'SAFE' ? 'down' : 'up'}>
                    {margin.maintenance_ratio_pct ? `${margin.maintenance_ratio_pct.toFixed(1)}%` : '∞ (无负债)'}
                  </b>
                </div>
                <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                  <div className="muted" style={{ fontSize: 10.5 }}>融资可用购买力</div>
                  <b>{fmtMoney(margin.margin_buying_power)}</b>
                </div>
                <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                  <div className="muted" style={{ fontSize: 10.5 }}>融资负债 / 利息</div>
                  <b>{fmtMoney(margin.margin_debt)} / {fmtNum(margin.accrued_interest)}</b>
                </div>
                <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                  <div className="muted" style={{ fontSize: 10.5 }}>融券空头市值</div>
                  <b>{fmtMoney(margin.short_market_value)}</b>
                </div>
              </div>

              {/* CSRC 3-Zone Maintenance Margin Ratio Risk Gauge (130% 强平 / 140% 追保 / 300% 提取) */}
              {(() => {
                const mr = margin.maintenance_ratio_pct;
                const clampedPct = mr === null || mr === undefined ? 100 : Math.max(0, Math.min(100, ((mr - 100) / 250) * 100));
                const riskLbl =
                  margin.risk_status === 'LIQUIDATION_130'
                    ? '🚨 低于130%平仓线'
                    : margin.risk_status === 'WARNING_140'
                      ? '⚠️ 低于140%警戒线'
                      : mr !== null && mr !== undefined && mr >= 300
                        ? '✅ 充裕 (≥300%可提取)'
                        : '🛡️ 担保比例安全';
                const riskCol =
                  margin.risk_status === 'LIQUIDATION_130'
                    ? '#cf1322'
                    : margin.risk_status === 'WARNING_140'
                      ? '#d46b08'
                      : '#009c67';
                const dailyBurn =
                  (margin.margin_debt * (margin.annual_rate_pct / 100)) / 360 +
                  (margin.short_market_value * ((margin.short_annual_rate_pct || 10.35) / 100)) / 360;
                return (
                  <div
                    className="mono"
                    style={{
                      marginTop: 7,
                      padding: '6px 8px',
                      borderRadius: 6,
                      background: '#fafbfc',
                      border: '1px solid #eaeef4',
                      fontSize: 10.5,
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                      <span style={{ fontWeight: 700, color: riskCol }}>{riskLbl}</span>
                      <span className="muted">
                        日息约 <b>¥{dailyBurn.toFixed(1)}</b>/日
                      </span>
                    </div>
                    <div style={{ position: 'relative', height: 8, borderRadius: 4, overflow: 'hidden', display: 'flex', background: '#edf0f5' }}>
                      <div style={{ width: '12%', background: '#ff4d4f' }} title="100%–130% 强制平仓红区" />
                      <div style={{ width: '4%', background: '#faad14' }} title="130%–140% 追保警戒黄区" />
                      <div style={{ width: '64%', background: '#52c41a' }} title="140%–300% 正常安全绿区" />
                      <div style={{ width: '20%', background: '#1677ff' }} title="≥300% 超额担保可提取区" />
                      <div
                        style={{
                          position: 'absolute',
                          left: `calc(${clampedPct.toFixed(1)}% - 2px)`,
                          top: 0,
                          bottom: 0,
                          width: 4,
                          background: '#111827',
                          borderRadius: 2,
                        }}
                        title={mr ? `当前维持担保比例 ${mr.toFixed(1)}%` : '当前无负债 (∞)'}
                      />
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', color: '#8c96a5', fontSize: 9.5, marginTop: 2 }}>
                      <span>130%强平</span>
                      <span>140%追保</span>
                      <span>300%提取</span>
                      <span>负债 {fmtMoney(margin.total_liability)}</span>
                    </div>
                  </div>
                );
              })()}

              <div
                style={{
                  marginTop: 7,
                  padding: '5px 8px',
                  borderRadius: 5,
                  background: marginCrowdingScore >= 72 ? '#fff1f0' : marginCrowdingScore >= 48 ? '#fff7e6' : '#f6ffed',
                  border: `1px solid ${marginCrowdingScore >= 72 ? '#ffa39e' : marginCrowdingScore >= 48 ? '#ffd591' : '#b7eb8f'}`,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  fontSize: 11,
                }}
              >
                <span style={{ color: '#555' }}>标的融资拥挤度 ({stockName})</span>
                <b
                  className="mono"
                  style={{
                    color: marginCrowdingScore >= 72 ? '#cf1322' : marginCrowdingScore >= 48 ? '#d46b08' : '#389e0d',
                  }}
                >
                  {marginCrowdingScore.toFixed(1)}/100 · {marginCrowdingLabel}
                </b>
              </div>

              {margin.margin_enabled && (
                <div style={{ display: 'flex', gap: 5, marginTop: 8, alignItems: 'center' }}>
                  <span style={{ fontSize: 11.5, color: '#666' }}>杠杆</span>
                  {[1.5, 2.0, 2.5].map((lv) => (
                    <button
                      key={lv}
                      className={`q-pill ${Math.abs(margin.max_leverage - lv) < 0.05 ? 'active' : ''}`}
                      onClick={() => handleToggleMargin(true, lv)}
                    >
                      {lv}x
                    </button>
                  ))}
                  <span className="muted mono" style={{ marginLeft: 'auto', fontSize: 10 }}>
                    融资{margin.annual_rate_pct.toFixed(2)}% / 融券{(margin.short_annual_rate_pct || 10.35).toFixed(2)}%
                  </span>
                </div>
              )}

              {(margin.margin_debt + margin.accrued_interest) > 0 && (
                <div style={{ display: 'flex', gap: 5, marginTop: 8 }}>
                  <input
                    className="ticket-input mono"
                    style={{ height: 26, fontSize: 12 }}
                    type="number"
                    value={repayAmt}
                    onChange={(e) => setRepayAmt(e.target.value)}
                  />
                  <button className="ctrl-btn" style={{ height: 26, flexShrink: 0 }} onClick={() => handleRepay()}>
                    偿还融资
                  </button>
                  <button
                    className="ctrl-btn danger"
                    style={{ height: 26, flexShrink: 0, fontWeight: 700 }}
                    onClick={() => handleRepay(Number((margin.margin_debt + margin.accrued_interest).toFixed(2)))}
                    title="一次性还清全部融资负债与应计利息"
                  >
                    一键全还
                  </button>
                </div>
              )}
            </div>

            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <b style={{ fontSize: 12.5 }}>
                  融券卖出做空 ({stockName} · ¥{fmtNum(lastPrice)})
                </b>
                {isStarSym && <span className="tag-mini tag-board">科创≥200股</span>}
                {isStSym && <span className="tag-mini tag-up">ST禁融券</span>}
              </div>
              {isStSym ? (
                <div
                  style={{
                    padding: '6px 8px',
                    borderRadius: 5,
                    background: '#fff7e6',
                    border: '1px solid #ffd591',
                    color: '#ad4e00',
                    fontSize: 11,
                    lineHeight: 1.45,
                  }}
                >
                  ⚠️ <b>{stockName}</b> 属于风险警示 (ST/*ST) 标的，依据沪深交易所两融细则禁止融券卖出；请切换主板/双创非 ST 标的体验提价规则融券做空。
                </div>
              ) : (
                <>
                  <div style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
                    <input
                      className="ticket-input mono"
                      style={{ height: 28, fontSize: 12 }}
                      type="number"
                      step={isStarSym ? 1 : 100}
                      min={isStarSym ? 200 : 100}
                      value={shortQty}
                      onChange={(e) => setShortQty(e.target.value)}
                      placeholder={isStarSym ? '融券股数(≥200)' : '融券股数(100倍)'}
                    />
                    <button
                      className="ctrl-btn success"
                      style={{ height: 28, flexShrink: 0, fontWeight: 700 }}
                      disabled={!margin.margin_enabled}
                      onClick={handleShortSell}
                    >
                      <Scale size={12} /> 融券卖出
                    </button>
                  </div>
                  {!margin.margin_enabled && (
                    <div className="muted" style={{ fontSize: 11 }}>请先在上方勾选「开通两融账户」后执行融券做空（遵守提价规则与冻结金隔离）。</div>
                  )}
                </>
              )}

              {shorts && shorts.positions.length > 0 && (
                <div style={{ marginTop: 10 }}>
                  <div style={{ fontSize: 11.5, fontWeight: 700, marginBottom: 4, display: 'flex', justifyContent: 'space-between' }}>
                    <span>当前融券空头负债 ({shorts.positions.length})</span>
                    <span className="mono muted" style={{ fontSize: 10.5 }}>冻结金 {fmtMoney(shorts.total_frozen_proceeds_rmb)}</span>
                  </div>
                  {shorts.positions.map((sp) => {
                    const isSpStar = sp.symbol.startsWith('sh688') || sp.symbol.startsWith('sh689');
                    const canHalf = isSpStar ? sp.short_qty >= 400 : sp.short_qty >= 200;
                    const halfQty = isSpStar ? Math.floor(sp.short_qty / 2) : Math.floor(sp.short_qty / 200) * 100;
                    return (
                    <div
                      key={sp.symbol}
                      className="mono"
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 6,
                        padding: '5px 6px',
                        borderRadius: 4,
                        background: '#f8f9fb',
                        marginBottom: 4,
                        fontSize: 11,
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <b>{sp.name}</b> {sp.short_qty}股 @¥{fmtNum(sp.avg_short_price)}
                        <div className={sp.unrealized_pnl >= 0 ? 'up' : 'down'}>
                          空盈 {sp.unrealized_pnl >= 0 ? '+' : ''}{fmtMoney(sp.unrealized_pnl)} ({sp.unrealized_pnl_pct.toFixed(1)}%)
                        </div>
                      </div>
                      <div style={{ display: 'inline-flex', gap: 3, flexShrink: 0 }}>
                        {canHalf && (
                          <button
                            className="ctrl-btn"
                            style={{ height: 24, padding: '0 6px', fontSize: 10.5 }}
                            onClick={() => handleCover(sp.symbol, halfQty)}
                            title={`买券还券平半仓 (${halfQty}股)`}
                          >
                            平半
                          </button>
                        )}
                        <button
                          className="ctrl-btn danger"
                          style={{ height: 24, padding: '0 6px', fontSize: 10.5 }}
                          onClick={() => handleCover(sp.symbol, sp.short_qty)}
                          title={`全额买券还券 (${sp.short_qty}股)`}
                        >
                          全平还券
                        </button>
                      </div>
                    </div>
                    );
                  })}
                </div>
              )}
            </div>
          </>
        )}

        {/* ==================== SUB-TAB 3: SUB-ACCOUNTS & KILL SWITCH ==================== */}
        {subTab === 'accounts' && (
          <>
            {breaker && (() => {
              const ddRatio = Math.min(100, (breaker.current_drawdown_pct / Math.max(0.5, breaker.max_drawdown_pct)) * 100);
              const dayLoss = Math.max(0, -breaker.current_day_pnl_pct);
              const dayRatio = Math.min(100, (dayLoss / Math.max(0.5, breaker.max_daily_loss_pct)) * 100);
              const freqRatio = Math.min(100, (breaker.orders_last_60s / Math.max(1, breaker.max_orders_per_minute)) * 100);
              const barColor = (r: number) => (r >= 85 ? '#cf1322' : r >= 60 ? '#fa8c16' : '#009c67');
              return (
                <div className="money-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <b style={{ fontSize: 13 }}>全局紧急停止 &amp; 机构硬熔断护栏</b>
                    <span className={`tag-mini ${breaker.kill_switch_active || breaker.tripped ? 'up' : 'down'}`} style={{ background: breaker.kill_switch_active || breaker.tripped ? '#fff1f0' : '#e6f7ee', fontWeight: 700 }}>
                      {breaker.kill_switch_active ? '已紧急熔断' : breaker.tripped ? '风控已触发' : breaker.enabled ? '护栏运行中' : '护栏已关'}
                    </span>
                  </div>

                  {/* Live 3-Gauge Telemetry */}
                  <div className="mono" style={{ display: 'flex', flexDirection: 'column', gap: 5, marginBottom: 8, background: '#fafbfc', border: '1px solid #edf0f5', borderRadius: 6, padding: '6px 8px', fontSize: 10.5 }}>
                    {[
                      { label: '组合回撤', cur: `${breaker.current_drawdown_pct.toFixed(2)}%`, lim: `${breaker.max_drawdown_pct.toFixed(1)}%`, pct: ddRatio },
                      { label: '当日亏损', cur: `${dayLoss.toFixed(2)}%`, lim: `${breaker.max_daily_loss_pct.toFixed(1)}%`, pct: dayRatio },
                      { label: '60s 报单频次', cur: `${breaker.orders_last_60s}笔`, lim: `${breaker.max_orders_per_minute}笔/分`, pct: freqRatio },
                    ].map((g) => (
                      <div key={g.label}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 2 }}>
                          <span className="muted">{g.label}</span>
                          <span>
                            <b style={{ color: barColor(g.pct) }}>{g.cur}</b>
                            <span className="muted"> / {g.lim}</span>
                          </span>
                        </div>
                        <div style={{ height: 5, borderRadius: 3, background: '#e8ecf2', overflow: 'hidden' }}>
                          <div style={{ width: `${Math.max(2, g.pct)}%`, height: '100%', background: barColor(g.pct), transition: 'width 0.2s' }} />
                        </div>
                      </div>
                    ))}
                  </div>

                  {/* Quick Risk Presets + Custom Threshold Inputs */}
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 4, marginBottom: 6 }}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, fontWeight: 600, cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={breaker.enabled}
                        onChange={(e) => handleSaveBreaker({ enabled: e.target.checked }, e.target.checked ? '已开启机构自动硬熔断护栏' : '已关闭自动硬熔断护栏')}
                      />
                      自动熔断
                    </label>
                    <div style={{ display: 'flex', gap: 3 }}>
                      {(
                        [
                          ['稳健', 5, 3, 20],
                          ['均衡', 10, 5, 40],
                          ['激进', 20, 10, 80],
                        ] as const
                      ).map(([lbl, dd, dl, fq]) => (
                        <button
                          key={lbl}
                          type="button"
                          className="q-pill"
                          style={{ fontSize: 10, padding: '1px 5px' }}
                          title={`一键设为 ${lbl} 护栏：回撤≤${dd}% / 日亏≤${dl}% / 限频≤${fq}笔/分`}
                          onClick={() =>
                            handleSaveBreaker(
                              { enabled: true, max_drawdown_pct: dd, max_daily_loss_pct: dl, max_orders_per_minute: fq },
                              `已套用【${lbl}】机构熔断护栏 (${dd}% / ${dl}% / ${fq}笔)`,
                            )
                          }
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="mono" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr) auto', gap: 4, alignItems: 'end', marginBottom: 6, fontSize: 10 }}>
                    <div style={{ minWidth: 0 }}>
                      <div className="muted" style={{ marginBottom: 2, whiteSpace: 'nowrap' }}>回撤上限%</div>
                      <input
                        className="ticket-input mono"
                        style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', height: 24, fontSize: 11, padding: '0 4px' }}
                        type="number"
                        step="0.5"
                        value={cbMaxDdStr}
                        onChange={(e) => { setCbMaxDdStr(e.target.value); setCbDirty(true); }}
                      />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div className="muted" style={{ marginBottom: 2, whiteSpace: 'nowrap' }}>日亏上限%</div>
                      <input
                        className="ticket-input mono"
                        style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', height: 24, fontSize: 11, padding: '0 4px' }}
                        type="number"
                        step="0.5"
                        value={cbMaxDayStr}
                        onChange={(e) => { setCbMaxDayStr(e.target.value); setCbDirty(true); }}
                      />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div className="muted" style={{ marginBottom: 2, whiteSpace: 'nowrap' }}>60s限频</div>
                      <input
                        className="ticket-input mono"
                        style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', height: 24, fontSize: 11, padding: '0 4px' }}
                        type="number"
                        step="5"
                        value={cbMaxFreqStr}
                        onChange={(e) => { setCbMaxFreqStr(e.target.value); setCbDirty(true); }}
                      />
                    </div>
                    <button
                      type="button"
                      className="ctrl-btn"
                      style={{ height: 24, fontSize: 10.5, padding: '0 8px', fontWeight: 700, flexShrink: 0 }}
                      onClick={() => handleSaveBreaker()}
                    >
                      保存
                    </button>
                  </div>

                  <div style={{ display: 'flex', gap: 10, fontSize: 10.5, color: '#555', marginBottom: 8 }}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={Boolean(breaker.auto_cancel_open_on_trip)}
                        onChange={(e) => handleSaveBreaker({ auto_cancel_open_on_trip: e.target.checked }, e.target.checked ? '已开启熔断时自动全撤挂单' : '已关闭熔断自动撤单')}
                      />
                      熔断自动撤挂单
                    </label>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 4, cursor: 'pointer' }}>
                      <input
                        type="checkbox"
                        checked={Boolean(breaker.auto_pause_algos_on_trip)}
                        onChange={(e) => handleSaveBreaker({ auto_pause_algos_on_trip: e.target.checked }, e.target.checked ? '已开启熔断时自动中止算法单' : '已关闭熔断自动停算法')}
                      />
                      自动中止算法单
                    </label>
                  </div>

                  <button
                    className={`ctrl-btn ${breaker.kill_switch_active || breaker.tripped ? 'success' : 'danger'}`}
                    style={{ width: '100%', justifyContent: 'center', height: 28, fontWeight: 700, fontSize: 11.5 }}
                    onClick={() => handleKillSwitch(!(breaker.kill_switch_active || breaker.tripped))}
                  >
                    <AlertOctagon size={13} />
                    {breaker.kill_switch_active || breaker.tripped ? '解除 Kill-Switch 恢复交易' : '一键触发 Kill-Switch (全撤单+禁下单)'}
                  </button>
                </div>
              );
            })()}

            {subAccounts && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>多策略隔离模拟子账户 ({subAccounts.accounts.length})</b>
                  <button
                    type="button"
                    className={`q-pill ${rankByPnl ? 'active' : ''}`}
                    style={{ fontSize: 10, padding: '1px 6px' }}
                    onClick={() => setRankByPnl((v) => !v)}
                  >
                    {rankByPnl ? '🏆 按收益排行' : '默认顺序'}
                  </button>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5, marginBottom: 10 }}>
                  {subAccounts.accounts.map((acc, idx) => {
                    const medal = rankByPnl && subAccounts.accounts.length > 1 ? (idx === 0 ? '🥇 ' : idx === 1 ? '🥈 ' : idx === 2 ? '🥉 ' : '') : '';
                    const canDelete = !acc.is_active && acc.account_id !== 'default';
                    return (
                      <div
                        key={acc.account_id}
                        style={{
                          padding: '6px 8px',
                          borderRadius: 6,
                          border: acc.is_active ? '1px solid #ff2436' : '1px solid #eaeaea',
                          background: acc.is_active ? '#fff9f9' : '#fafafa',
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: 6,
                        }}
                      >
                        <div className="mono" style={{ fontSize: 11, minWidth: 0, flex: 1 }}>
                          <div style={{ fontWeight: 700, color: '#222', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {medal}{acc.label || acc.account_id}{' '}
                            {acc.is_active && <span style={{ color: '#ff2436', fontSize: 10 }}>● 当前</span>}
                          </div>
                          <div className="muted" style={{ fontSize: 10.5 }}>
                            权益 <b>{fmtMoney(acc.total_equity)}</b> ·{' '}
                            <span className={acc.total_pnl_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                              {acc.total_pnl_pct >= 0 ? '+' : ''}{acc.total_pnl_pct.toFixed(1)}%
                            </span>
                          </div>
                          <div className="muted" style={{ fontSize: 9.5, marginTop: 1 }}>
                            持{acc.positions_count}股 · {acc.trade_count}笔 · 胜{acc.win_rate_pct.toFixed(0)}% · 撤-{acc.max_drawdown_pct.toFixed(1)}%
                            {acc.margin_debt > 0 ? ` · 融债${fmtMoney(acc.margin_debt)}` : ''}
                          </div>
                        </div>
                        <div style={{ display: 'inline-flex', gap: 4, flexShrink: 0 }}>
                          {!acc.is_active && (
                            <button
                              className="ctrl-btn"
                              style={{ height: 24, fontSize: 10.5, padding: '0 6px' }}
                              onClick={() => handleActivateAccount(acc.account_id)}
                            >
                              <UserCheck size={11} /> 切换
                            </button>
                          )}
                          {canDelete && (
                            <button
                              className="ctrl-btn danger"
                              style={{ height: 24, padding: '0 5px' }}
                              title={`删除子账户 ${acc.label || acc.account_id}`}
                              onClick={() => handleDeleteAccount(acc.account_id, acc.label || acc.account_id)}
                            >
                              <Trash2 size={11} />
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 8, display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <b style={{ fontSize: 12 }}>新建隔离模拟子账户</b>
                    <div style={{ display: 'flex', gap: 3 }}>
                      {(
                        [
                          ['50万', '500000'],
                          ['100万', '1000000'],
                          ['500万', '5000000'],
                        ] as const
                      ).map(([lbl, v]) => (
                        <button
                          key={lbl}
                          type="button"
                          className={`q-pill ${newAccCash === v ? 'active' : ''}`}
                          style={{ fontSize: 9.5, padding: '0 5px' }}
                          onClick={() => setNewAccCash(v)}
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 5 }}>
                    <input
                      className="ticket-input"
                      style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', height: 26, fontSize: 11.5 }}
                      placeholder="英文ID (如 quant-1)"
                      value={newAccId}
                      onChange={(e) => setNewAccId(e.target.value)}
                    />
                    <input
                      className="ticket-input"
                      style={{ width: '100%', minWidth: 0, boxSizing: 'border-box', height: 26, fontSize: 11.5 }}
                      placeholder="名称 (如 游资打板户)"
                      value={newAccLabel}
                      onChange={(e) => setNewAccLabel(e.target.value)}
                    />
                  </div>
                  <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}>
                    <input
                      className="ticket-input mono"
                      style={{ flex: 1, minWidth: 0, boxSizing: 'border-box', height: 26, fontSize: 11.5 }}
                      type="number"
                      value={newAccCash}
                      onChange={(e) => setNewAccCash(e.target.value)}
                      placeholder="初始资金"
                    />
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 3, fontSize: 10.5, whiteSpace: 'nowrap', cursor: 'pointer' }}>
                      <input type="checkbox" checked={newAccMargin} onChange={(e) => setNewAccMargin(e.target.checked)} />
                      含两融
                    </label>
                    <button className="ctrl-btn danger" style={{ height: 26, flexShrink: 0 }} onClick={handleCreateAccount}>
                      <Plus size={12} /> 创建
                    </button>
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
};
