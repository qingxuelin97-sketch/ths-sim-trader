import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  Award,
  Bell,
  FastForward,
  Flame,
  Layers,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  TrendingUp,
  X,
  Zap,
} from 'lucide-react';
import { api, fmtMoney, fmtNum } from '../api';
import type {
  AuctionStateResponse,
  CatalystType,
  ChartPatternsResponse,
  ChipProfileResponse,
  KeyLevelsResponse,
  KlineCampaignResponse,
  MarketAttentionResponse,
  MtfConfluenceResponse,
  OrderflowFootprintResponse,
  OrderflowTacticalResponse,
  QuantFactorsResponse,
  Side,
  SimCapitalFlowResponse,
  SimLhbResponse,
  StockMicrostructureResponse,
  StockRegimeResponse,
  StockVolumeProfileResponse,
  TacticalPlayType,
} from '../types';

type SubTab = 'campaign' | 'tactical' | 'chips' | 'footprint';

interface Props {
  symbol: string;
  stockName: string;
  onPickPrice?: (price: number, suggestedSide?: Side) => void;
  onSimulateDaysDone: (days: number, tradingDayAfter: number, summary: string) => void;
  onOpenProLab: (tab: 'kline-audit' | 'realism' | 'radar' | 'risk' | 'replay' | 'quant') => void;
  onNotify: (msg: string, level?: 'ok' | 'warn' | 'err') => void;
  onClose?: () => void;
}

const STAGE_STYLE: Record<string, { color: string; bg: string }> = {
  BOX_ACCUMULATION: { color: '#1677ff', bg: '#e6f4ff' },
  GOLDEN_PIT_SHAKEOUT: { color: '#d46b08', bg: '#fff7e6' },
  BREAKOUT_RETEST: { color: '#cf1322', bg: '#fff1f0' },
  TREND_MARKUP: { color: '#ff2436', bg: '#fff0f1' },
  HIGH_DISTRIBUTION: { color: '#722ed1', bg: '#f9f0ff' },
  DOWNTREND_REPAIR: { color: '#009c67', bg: '#e6f7ee' },
};

const CVD_LABEL: Record<string, { text: string; color: string; bg: string }> = {
  BULLISH_ABSORPTION: { text: '底背离·暗中吸筹', color: '#cf1322', bg: '#fff1f0' },
  BEARISH_DISTRIBUTION: { text: '顶背离·拉高派发', color: '#009c67', bg: '#e6f7ee' },
  ALIGNED_BULL: { text: '量价齐升·主买推进', color: '#ff2436', bg: '#fff2f0' },
  ALIGNED_BEAR: { text: '量价齐跌·主卖砸盘', color: '#009c67', bg: '#eef8f2' },
  NEUTRAL: { text: '多空量价均衡', color: '#666666', bg: '#f5f5f5' },
};

const MA_ALIGN_CN: Record<string, { text: string; color: string }> = {
  BULL_ALIGNED: { text: '多头排列', color: '#cf1322' },
  BULLISH: { text: '多头排列', color: '#cf1322' },
  BEAR_ALIGNED: { text: '空头排列', color: '#009c67' },
  BEARISH: { text: '空头排列', color: '#009c67' },
  CONVERGING: { text: '均线粘合', color: '#722ed1' },
  MIXED: { text: '震荡交织', color: '#475569' },
  NEUTRAL: { text: '均线纠缠', color: '#475569' },
};

const SESSION_PHASE_CN: Record<string, string> = {
  OPEN_AUCTION_CANCEL: '开盘竞价·可撤',
  OPEN_AUCTION_LOCKED: '开盘竞价·锁撤',
  PRE_OPEN_WAIT: '待连续竞价',
  CONTINUOUS_AM: '早盘连续竞价',
  LUNCH_BREAK: '午间休市',
  CONTINUOUS_PM: '午盘连续竞价',
  CLOSE_AUCTION_LOCKED: '收盘竞价·锁撤',
  AFTER_HOURS_FIXED: '盘后固定定价',
  CLOSED: '已收盘',
};

const TREND_BIAS_CN: Record<string, string> = {
  STRONG_BULL: '强多头',
  BULL: '偏多',
  NEUTRAL: '震荡',
  BEAR: '偏空',
  STRONG_BEAR: '强空头',
};

const VOL_REGIME_CN: Record<string, string> = {
  LOW_VOL: '低波压缩',
  NORMAL: '常态波动',
  NORMAL_VOL: '常态波动',
  HIGH_VOL: '高波放大',
  EXTREME: '极端巨震',
  EXTREME_VOL: '极端巨震',
};

const TACTICAL_BUTTONS: Array<{ key: TacticalPlayType; label: string; desc: string; tone: string }> = [
  { key: 'PRESS_ACCUMULATE', label: '压单吸筹', desc: '卖二假压单+暗盘冰山低吸', tone: 'danger' },
  { key: 'SUPPORT_DISTRIBUTE', label: '托单派发', desc: '买二假托单+暗中逢高出货', tone: 'success' },
  { key: 'SHAKEOUT_STOP_HUNT', label: '洗盘挖坑', desc: '急砸击穿止损位后反手扫货', tone: 'gold-btn' },
  { key: 'BULL_TRAP_FAKEOUT', label: '诱多假突破', desc: '急拉吸引跟风后反手派发', tone: '' },
];

const CATALYST_OPTIONS: Array<{ key: CatalystType; label: string; bull: boolean }> = [
  { key: 'EARNINGS_BEAT', label: '业绩超预期', bull: true },
  { key: 'POLICY_TAILWIND', label: '政策重大利好', bull: true },
  { key: 'MAJOR_CONTRACT', label: '签下大额订单', bull: true },
  { key: 'REGULATORY_INQUIRY', label: '交易所问询函', bull: false },
  { key: 'SHAREHOLDER_REDUCE', label: '大股东减持', bull: false },
  { key: 'EARNINGS_MISS', label: '业绩不及预期', bull: false },
];

export const MainForceDrawer: React.FC<Props> = ({
  symbol,
  stockName,
  onPickPrice,
  onSimulateDaysDone,
  onOpenProLab,
  onNotify,
  onClose,
}) => {
  const [subTab, setSubTab] = useState<SubTab>('campaign');
  const [campaign, setCampaign] = useState<KlineCampaignResponse | null>(null);
  const [tactical, setTactical] = useState<OrderflowTacticalResponse | null>(null);
  const [auction, setAuction] = useState<AuctionStateResponse | null>(null);
  const [sealTrace, setSealTrace] = useState<Awaited<ReturnType<typeof api.getBoardSealTrace>> | null>(null);
  const [chips, setChips] = useState<ChipProfileResponse | null>(null);
  const [simLhb, setSimLhb] = useState<SimLhbResponse | null>(null);
  const [footprint, setFootprint] = useState<OrderflowFootprintResponse | null>(null);
  const [mtf, setMtf] = useState<MtfConfluenceResponse | null>(null);
  const [keyLevels, setKeyLevels] = useState<KeyLevelsResponse | null>(null);
  const [patterns, setPatterns] = useState<ChartPatternsResponse | null>(null);
  const [attention, setAttention] = useState<MarketAttentionResponse | null>(null);
  const [volProfile, setVolProfile] = useState<StockVolumeProfileResponse | null>(null);
  const [simFlow, setSimFlow] = useState<SimCapitalFlowResponse | null>(null);
  const [microDiag, setMicroDiag] = useState<StockMicrostructureResponse | null>(null);
  const [quantFac, setQuantFac] = useState<QuantFactorsResponse | null>(null);
  const [stockRegime, setStockRegime] = useState<StockRegimeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [simRunning, setSimRunning] = useState<number | null>(null);
  const [playBusy, setPlayBusy] = useState<string | null>(null);
  const [catBusy, setCatBusy] = useState<string | null>(null);
  const [propagateSector, setPropagateSector] = useState(true);
  const [sealHoverIdx, setSealHoverIdx] = useState<number | null>(null);

  const handleQuickLevelAlert = async (price: number, metric: 'PRICE_GTE' | 'PRICE_LTE', label: string) => {
    if (!price || price <= 0) return;
    try {
      await api.createAlert({
        symbol,
        metric,
        threshold: Number(price.toFixed(2)),
        one_shot: true,
        note: `${label} ¥${price.toFixed(2)}`,
      });
      onNotify(
        `🔔 已设 ${stockName} ${metric === 'PRICE_GTE' ? '上破' : '下破'} ¥${price.toFixed(2)} (${label}) 实时预警`,
        'ok',
      );
    } catch (e: any) {
      onNotify(`创建预警失败：${e?.message || e}`, 'err');
    }
  };

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      if (subTab === 'campaign') {
        const res = await api.getKlineCampaign(symbol);
        setCampaign(res);
      } else if (subTab === 'tactical') {
        const [tac, auc, att, vp, st] = await Promise.all([
          api.getTacticalOrderflow(symbol),
          api.getAuctionState(symbol),
          api.getMarketAttention(symbol).catch(() => null),
          api.getStockVolumeProfile(symbol).catch(() => null),
          api.getBoardSealTrace(symbol).catch(() => null),
        ]);
        setTactical(tac);
        setAuction(auc);
        setAttention(att);
        setVolProfile(vp);
        setSealTrace(st);
      } else if (subTab === 'chips') {
        const [cyq, lhb, scf] = await Promise.all([
          api.getChipProfile(symbol),
          api.getSimLhb(symbol),
          api.getSimCapitalFlow(symbol).catch(() => null),
        ]);
        setChips(cyq);
        setSimLhb(lhb);
        setSimFlow(scf);
      } else {
        const [fp, mt, kl, pt, mc, qf, rg] = await Promise.all([
          api.getOrderflowFootprint(symbol, 200),
          api.getMtfConfluence(symbol),
          api.getKeyLevels(symbol),
          api.getChartPatterns(symbol),
          api.getStockMicrostructure(symbol).catch(() => null),
          api.getStockFactors(symbol).catch(() => null),
          api.getStockRegime(symbol).catch(() => null),
        ]);
        setFootprint(fp);
        setMtf(mt);
        setKeyLevels(kl);
        setPatterns(pt);
        setMicroDiag(mc);
        setQuantFac(qf);
        setStockRegime(rg);
      }
    } catch {
      // non-fatal background refresh
    } finally {
      setLoading(false);
    }
  }, [symbol, subTab]);

  useEffect(() => {
    loadData();
    const timer = setInterval(loadData, 4000);
    return () => clearInterval(timer);
  }, [loadData]);

  const handleSimDays = async (days: number) => {
    setSimRunning(days);
    try {
      const res = await api.simulateDays(days, [], true);
      onSimulateDaysDone(days, res.trading_day_after, res.summary);
      await loadData();
    } catch (e: any) {
      onNotify(`连演失败：${e?.message || e}`, 'err');
    } finally {
      setSimRunning(null);
    }
  };

  const handleNextDayAuction = async () => {
    setSimRunning(99);
    try {
      const res = await api.advanceTradingDay(true, true);
      onSimulateDaysDone(1, res.trading_day, `已切至第 ${res.trading_day} 日 09:15 开盘集合竞价演练（09:15–09:20 可撤单诱多段）`);
      await loadData();
    } catch (e: any) {
      onNotify(`切换竞价演练失败：${e?.message || e}`, 'err');
    } finally {
      setSimRunning(null);
    }
  };

  const handleForceStage = async (stage: string) => {
    try {
      const res = await api.setKlineCampaignStage(symbol, stage);
      setCampaign(res);
      onNotify(`🎬 主力导演台：${stockName} 已切换至【${res.stage_cn}】（今日剧本：${res.today_script_cn}）`, 'ok');
    } catch (e: any) {
      onNotify(`切换主力周期失败：${e?.message || e}`, 'err');
    }
  };

  const handleTriggerPlay = async (playType: TacticalPlayType) => {
    setPlayBusy(playType);
    try {
      const res = await api.triggerTacticalPlay(symbol, playType, 20);
      setTactical(res);
      onNotify(
        playType === 'NONE'
          ? `已解除 ${stockName} 盘口主力战术剧本`
          : `已启动 ${stockName} 主力剧本【${res.tactical_play_cn}】`,
        'ok',
      );
    } catch (e: any) {
      onNotify(`触发战术失败：${e?.message || e}`, 'err');
    } finally {
      setPlayBusy(null);
    }
  };

  const handleInjectCatalyst = async (catalystType: CatalystType, label: string) => {
    setCatBusy(catalystType);
    try {
      const res = await api.injectCatalyst({
        symbol,
        catalyst_type: catalystType,
        intensity: 1.2,
        propagate_to_sector: propagateSector,
      });
      onNotify(
        `已发布催化【${label}】公允价 ${res.fair_value_shift_pct >= 0 ? '+' : ''}${res.fair_value_shift_pct.toFixed(2)}%${res.affected_sector_peers.length > 0 ? `，共振传导 ${res.affected_sector_peers.length} 只同板块股` : ''}`,
        res.direction === 'BULL' ? 'ok' : 'warn',
      );
    } catch (e: any) {
      onNotify(`催化注入失败：${e?.message || e}`, 'err');
    } finally {
      setCatBusy(null);
    }
  };

  const stageStyle = STAGE_STYLE[campaign?.stage || ''] || { color: '#333', bg: '#f5f5f5' };
  const cvdBadge = CVD_LABEL[tactical?.cvd_divergence || 'NEUTRAL'] || CVD_LABEL.NEUTRAL;

  return (
    <aside className="right-drawer">
      <div className="drawer-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <Flame size={15} color="#ff2436" />
          <span className="drawer-title">主力画线 · 盘口战术</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button
            className="ctrl-btn"
            style={{ height: 22, padding: '0 6px', fontSize: 11 }}
            onClick={loadData}
            title="立即刷新主力与盘口诊断"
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
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', borderBottom: '1px solid #f0f0f0', background: '#fafafa' }}>
        {[
          { id: 'campaign' as SubTab, label: '多日画线' },
          { id: 'tactical' as SubTab, label: '盘口战术' },
          { id: 'chips' as SubTab, label: '筹码/龙虎' },
          { id: 'footprint' as SubTab, label: '足迹/共振' },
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
        {/* ==================== SUB-TAB 1: MULTI-DAY MAIN-FORCE K-LINE CAMPAIGN ==================== */}
        {subTab === 'campaign' && (
          <>
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                <b style={{ fontSize: 13 }}>全市场多日连续推演</b>
                <button
                  className="ctrl-btn"
                  style={{ height: 22, fontSize: 11, color: '#1677ff', borderColor: '#bae0ff' }}
                  onClick={() => onOpenProLab('kline-audit')}
                >
                  全池体检表 →
                </button>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 5 }}>
                {[1, 5, 10, 20].map((d) => (
                  <button
                    key={d}
                    className={`ctrl-btn ${d === 5 || d === 10 ? 'danger' : ''}`}
                    style={{ justifyContent: 'center', height: 28, fontSize: 11.5, fontWeight: 700 }}
                    disabled={simRunning !== null}
                    onClick={() => handleSimDays(d)}
                  >
                    <FastForward size={11} />
                    {simRunning === d ? '...' : `+${d}日`}
                  </button>
                ))}
              </div>
              <button
                className="ctrl-btn"
                style={{ width: '100%', justifyContent: 'center', height: 26, fontSize: 11, fontWeight: 700, marginTop: 6, color: '#722ed1', borderColor: '#d3adf7', background: '#f9f0ff' }}
                disabled={simRunning !== null}
                onClick={handleNextDayAuction}
              >
                {simRunning === 99 ? '切换中...' : '🔔 切次日并进入 09:15 开盘集合竞价演练'}
              </button>
              <div style={{ marginTop: 8, paddingTop: 7, borderTop: '1px dashed #ececec' }}>
                <div style={{ fontSize: 11, color: '#555', fontWeight: 700, marginBottom: 5 }}>
                  🎬 主力周期导演台（指定 {stockName} 下一阶段画线形态）
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 4 }}>
                  {(
                    [
                      ['BOX_ACCUMULATION', '箱体吸筹'],
                      ['GOLDEN_PIT_SHAKEOUT', '挖黄金坑'],
                      ['BREAKOUT_RETEST', '突破回踩'],
                      ['TREND_MARKUP', '均线主升'],
                      ['HIGH_DISTRIBUTION', '高位派发'],
                      ['DOWNTREND_REPAIR', '阴跌出清'],
                    ] as const
                  ).map(([stKey, stLbl]) => (
                    <button
                      key={stKey}
                      className={`q-pill ${campaign?.stage === stKey ? 'active' : ''}`}
                      style={{ fontSize: 10.5, padding: '3px 4px', textAlign: 'center' }}
                      onClick={() => handleForceStage(stKey)}
                    >
                      {stLbl}
                    </button>
                  ))}
                </div>
              </div>
              <div className="muted" style={{ fontSize: 11, marginTop: 6, lineHeight: 1.45 }}>
                所有股票同步按主力多日周期、MA5/10/20、MACD/BOLL 及板块主线轮动协同画 K 线，并同步生成 5/15/30/60 分连续线。
              </div>
            </div>

            {campaign ? (
              <>
                <div className="money-card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <span
                      style={{
                        padding: '2px 8px',
                        borderRadius: 4,
                        fontSize: 12,
                        fontWeight: 700,
                        color: stageStyle.color,
                        background: stageStyle.bg,
                      }}
                    >
                      {campaign.stage_cn}
                    </span>
                    <span className="mono" style={{ fontSize: 11.5, color: '#666' }}>
                      第 {campaign.day_in_stage}/{campaign.stage_duration} 天 · 工艺{' '}
                      <b className="up">{campaign.kline_craftsmanship_score.toFixed(1)}</b>
                    </span>
                  </div>

                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, fontSize: 11.5, marginTop: 8 }} className="mono">
                    <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>主力成本 / 浮盈</div>
                      <div>
                        <b>¥{fmtNum(campaign.main_force_cost)}</b>{' '}
                        <span className={campaign.main_force_pnl_pct >= 0 ? 'up' : 'down'}>
                          ({campaign.main_force_pnl_pct >= 0 ? '+' : ''}{campaign.main_force_pnl_pct.toFixed(1)}%)
                        </span>
                      </div>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>均线结构 / 量能倍</div>
                      <div>
                        <b style={{ color: MA_ALIGN_CN[campaign.ma_alignment]?.color || '#333' }}>
                          {MA_ALIGN_CN[campaign.ma_alignment]?.text || campaign.ma_alignment}
                        </b>{' '}
                        · {campaign.today_vol_scale.toFixed(2)}x
                      </div>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>MACD 信号</div>
                      <div style={{ fontWeight: 700, color: campaign.macd_hist >= 0 ? '#ff2436' : '#009c67' }}>
                        {campaign.macd_signal} ({campaign.macd_hist >= 0 ? '+' : ''}{campaign.macd_hist.toFixed(3)})
                      </div>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                      <div className="muted" style={{ fontSize: 10.5 }}>BOLL 带宽</div>
                      <div>
                        <b>{campaign.boll_bandwidth_pct.toFixed(1)}%</b>{' '}
                        <span className="muted">{campaign.boll_bandwidth_pct <= 9 ? '(极致收口)' : ''}</span>
                      </div>
                    </div>
                  </div>

                  <div style={{ marginTop: 8, padding: '7px 8px', borderRadius: 6, background: '#fffaf8', border: '1px solid #ffe4de', fontSize: 11.5, lineHeight: 1.55 }}>
                    <div>
                      <b style={{ color: '#cf1322' }}>今日画线剧本：</b>{campaign.today_script_cn}
                    </div>
                    <div>
                      <b style={{ color: '#722ed1' }}>高阶组合形态：</b>{campaign.active_setup_cn}
                    </div>
                    <div className="mono" style={{ fontSize: 11, color: '#555' }}>
                      MA5:{fmtNum(campaign.ma5)} · MA10:{fmtNum(campaign.ma10)} · MA20:{fmtNum(campaign.ma20)} · 颈线:{fmtNum(campaign.neckline_price)}
                    </div>
                    <div style={{ fontSize: 11, color: '#555' }}>
                      尾盘护线目标：{campaign.closing_defense_label} (¥{fmtNum(campaign.closing_defense_ma)})
                      {campaign.closing_defense_triggered ? ' ✅ 已触发拉尾盘护盘' : ''}
                    </div>
                    <div style={{ fontSize: 11, color: '#666' }}>缺口状态：{campaign.active_gap_status}</div>
                  </div>

                  {campaign.main_force_counterplay_mode !== 'NONE' && (
                    <div
                      style={{
                        marginTop: 8,
                        padding: '7px 8px',
                        borderRadius: 6,
                        background: '#fff1f0',
                        border: '1px solid #ffccc7',
                        fontSize: 11.5,
                        color: '#cf1322',
                        lineHeight: 1.45,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontWeight: 700 }}>
                        <ShieldAlert size={13} />
                        检测到你重仓占日均成交 {campaign.user_position_adv_pct.toFixed(1)}% · 主力反博弈触发！
                      </div>
                      <div style={{ marginTop: 2 }}>{campaign.main_force_counterplay_note}</div>
                    </div>
                  )}

                  {campaign.detected_patterns.length > 0 && (
                    <div style={{ marginTop: 8, display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                      {campaign.detected_patterns.map((p) => (
                        <span
                          key={p}
                          style={{
                            fontSize: 11,
                            padding: '1px 6px',
                            borderRadius: 3,
                            background: '#fff7e6',
                            color: '#d46b08',
                            border: '1px solid #ffd591',
                          }}
                        >
                          {p}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {campaign.recent_campaign_notes.length > 0 && (
                  <div className="money-card">
                    <b style={{ fontSize: 12.5, display: 'block', marginBottom: 6 }}>主力做盘日志</b>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                      {campaign.recent_campaign_notes.slice(-6).reverse().map((note, idx) => (
                        <div key={idx} style={{ fontSize: 11, color: '#555', lineHeight: 1.45, borderLeft: '2px solid #ffccc7', paddingLeft: 6 }}>
                          {note}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div style={{ padding: 16, color: '#999', textAlign: 'center' }}>正在读取主力画线周期...</div>
            )}
          </>
        )}

        {/* ==================== SUB-TAB 2: TACTICAL ORDERFLOW, AUCTION & CATALYST ==================== */}
        {subTab === 'tactical' && (
          <>
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <b style={{ fontSize: 13 }}>盘中主力盘口战术剧本</b>
                {tactical && tactical.active_tactical_play !== 'NONE' && (
                  <span className="tag-mini" style={{ background: '#fff1f0', color: '#cf1322', fontWeight: 700 }}>
                    {tactical.tactical_play_cn} ({tactical.tactical_ticks_left}t)
                  </span>
                )}
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
                {TACTICAL_BUTTONS.map((btn) => (
                  <button
                    key={btn.key}
                    className={`ctrl-btn ${btn.tone} ${tactical?.active_tactical_play === btn.key ? 'danger' : ''}`}
                    style={{ justifyContent: 'center', height: 28, fontSize: 11.5, fontWeight: 600 }}
                    disabled={playBusy !== null}
                    title={btn.desc}
                    onClick={() => handleTriggerPlay(btn.key)}
                  >
                    <Zap size={11} />
                    {playBusy === btn.key ? '执行中...' : btn.label}
                  </button>
                ))}
              </div>
              {tactical && tactical.active_tactical_play !== 'NONE' && (
                <button
                  className="ctrl-btn"
                  style={{ width: '100%', justifyContent: 'center', marginTop: 6, height: 24, fontSize: 11 }}
                  onClick={() => handleTriggerPlay('NONE')}
                >
                  解除当前战术剧本，恢复常规多空博弈
                </button>
              )}
            </div>

            {tactical && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>订单流 CVD 量价背离 & 暗盘雷达</b>
                  <span
                    style={{
                      padding: '1px 6px',
                      borderRadius: 4,
                      fontSize: 11,
                      fontWeight: 700,
                      color: cvdBadge.color,
                      background: cvdBadge.bg,
                    }}
                  >
                    {cvdBadge.text}
                  </span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6, fontSize: 11.5 }} className="mono">
                  <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                    <div className="muted" style={{ fontSize: 10.5 }}>窗口净订单流 CVD</div>
                    <div className={tactical.cvd_net_rmb >= 0 ? 'up' : 'down'} style={{ fontWeight: 700 }}>
                      {tactical.cvd_net_rmb >= 0 ? '+' : ''}{fmtMoney(tactical.cvd_net_rmb)}
                    </div>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '5px 7px', borderRadius: 5 }}>
                    <div className="muted" style={{ fontSize: 10.5 }}>机构 vs 散户 CVD</div>
                    <div>
                      <span className={tactical.inst_cvd_rmb >= 0 ? 'up' : 'down'}>{fmtMoney(tactical.inst_cvd_rmb)}</span>
                      {' / '}
                      <span className={tactical.retail_cvd_rmb >= 0 ? 'up' : 'down'}>{fmtMoney(tactical.retail_cvd_rmb)}</span>
                    </div>
                  </div>
                </div>
                <div style={{ marginTop: 6, fontSize: 11.5, lineHeight: 1.55, color: '#444' }}>
                  <div>
                    异常假墙：
                    {tactical.spoof_wall_active ? (
                      <b className="up">
                        {tactical.spoof_wall_side === 'SELL' ? '卖盘大压单墙' : '买盘大托单墙'} ({tactical.spoof_wall_lots}手)
                      </b>
                    ) : (
                      <span className="muted">暂未检测到明显假压/托墙</span>
                    )}
                  </div>
                  <div>
                    暗盘冰山：
                    {tactical.iceberg_active_side ? (
                      <b style={{ color: '#722ed1' }}>
                        {tactical.iceberg_active_side === 'BUY' ? '买方隐藏吸筹冰山' : '卖方隐藏出货冰山'} (隐藏 {tactical.iceberg_hidden_lots}手)
                      </b>
                    ) : (
                      <span className="muted">无活跃冰山隐单</span>
                    )}
                  </div>
                  <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>{tactical.diagnosis}</div>
                </div>
              </div>
            )}

            {sealTrace && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>📈 涨停封单资金曲线 & 炸板强度追踪</b>
                  <span
                    style={{
                      padding: '1px 6px',
                      borderRadius: 4,
                      fontSize: 10.5,
                      fontWeight: 700,
                      background:
                        sealTrace.board_state === 'SEALED' || sealTrace.board_state === 'RESEALED'
                          ? '#fff1f0'
                          : sealTrace.board_state === 'BROKEN_BATTLE'
                            ? '#fff7e6'
                            : '#f5f5f5',
                      color:
                        sealTrace.board_state === 'SEALED' || sealTrace.board_state === 'RESEALED'
                          ? '#cf1322'
                          : sealTrace.board_state === 'BROKEN_BATTLE'
                            ? '#d46b08'
                            : '#666',
                    }}
                  >
                    {sealTrace.risk_label || sealTrace.board_state}
                  </span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 5, fontSize: 11 }} className="mono">
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>当前封单</div>
                    <b className="up">{sealTrace.cur_seal_lots}手</b>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>峰值封单</div>
                    <b>{sealTrace.peak_seal_lots}手</b>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>速率/炸板</div>
                    <b className={sealTrace.seal_delta_lots_per_min >= 0 ? 'up' : 'down'}>
                      {sealTrace.seal_delta_lots_per_min >= 0 ? '+' : ''}
                      {sealTrace.seal_delta_lots_per_min.toFixed(0)}/m · {sealTrace.broken_board_count}次
                    </b>
                  </div>
                </div>
                {sealTrace.points && sealTrace.points.length >= 2 ? (
                  (() => {
                    const pts = sealTrace.points.slice(-60);
                    const maxL = Math.max(1, ...pts.map((p) => p.seal_lots));
                    const W = 280;
                    const H = 56;
                    const coords = pts.map((p, idx) => {
                      const x = (idx / Math.max(1, pts.length - 1)) * (W - 8) + 4;
                      const y = H - 6 - (p.seal_lots / maxL) * (H - 12);
                      return { x, y };
                    });
                    const polyStr = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
                    const areaPath = `M 4,${H - 6} L ${coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' L ')} L ${(W - 4).toFixed(1)},${H - 6} Z`;
                    const hIdx = sealHoverIdx !== null && pts[sealHoverIdx] ? sealHoverIdx : null;
                    const hPt = hIdx !== null ? pts[hIdx] : null;
                    return (
                      <div style={{ marginTop: 6, background: '#fff9f9', border: '1px solid #ffecec', borderRadius: 5, padding: '4px 6px' }}>
                        <svg
                          viewBox={`0 0 ${W} ${H}`}
                          style={{ width: '100%', height: 56, display: 'block', cursor: 'crosshair' }}
                          onMouseLeave={() => setSealHoverIdx(null)}
                          onMouseMove={(e) => {
                            const rect = e.currentTarget.getBoundingClientRect();
                            const frac = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
                            setSealHoverIdx(Math.round(frac * (pts.length - 1)));
                          }}
                        >
                          <path d={areaPath} fill="rgba(255,36,54,0.14)" />
                          <polyline fill="none" stroke="#ff2436" strokeWidth="1.6" points={polyStr} />
                          {hIdx !== null && coords[hIdx] && (
                            <g>
                              <line x1={coords[hIdx].x} y1={4} x2={coords[hIdx].x} y2={H - 6} stroke="#cf1322" strokeDasharray="2 2" strokeWidth="0.9" />
                              <circle cx={coords[hIdx].x} cy={coords[hIdx].y} r="3" fill="#ff2436" stroke="#fff" strokeWidth="1.2" />
                            </g>
                          )}
                        </svg>
                        <div className="mono muted" style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10 }}>
                          {hPt ? (
                            <>
                              <span style={{ color: '#cf1322', fontWeight: 700 }}>⏱ {hPt.time_str}</span>
                              <span style={{ color: '#cf1322', fontWeight: 700 }}>封单 {hPt.seal_lots}手</span>
                              <span>峰 {maxL}手</span>
                            </>
                          ) : (
                            <>
                              <span>{pts[0].time_str}</span>
                              <span>采样 {pts.length} 点 · 峰 {maxL}手</span>
                              <span>{pts[pts.length - 1].time_str}</span>
                            </>
                          )}
                        </div>
                      </div>
                    );
                  })()
                ) : (
                  <div style={{ marginTop: 6, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6, fontSize: 11, color: '#64748b' }}>
                    <span>触发涨停封板后实时绘制封单量/撤单流速曲线</span>
                    <button
                      className="ctrl-btn danger"
                      style={{ height: 22, padding: '0 8px', fontSize: 10.5, fontWeight: 700, flexShrink: 0 }}
                      onClick={async () => {
                        try {
                          await api.simControl({ symbol, scenario: 'RALLY_LIMIT_UP' });
                          onNotify(`已触发 ${stockName} 拉涨停演练，封单曲线即将开始采样`, 'ok');
                          setTimeout(() => { void loadData(); }, 1200);
                        } catch (e: any) {
                          onNotify(`触发失败：${e?.message || e}`, 'err');
                        }
                      }}
                    >
                      🔥 拉涨停演练
                    </button>
                  </div>
                )}
              </div>
            )}

            {auction && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <b style={{ fontSize: 12.5 }}>集合竞价 & 涨跌停磁吸效应</b>
                  <span className="mono" style={{ fontSize: 11, color: '#666' }}>{auction.sim_time_str}</span>
                </div>
                <div style={{ fontSize: 11.5, lineHeight: 1.55, color: '#444' }} className="mono">
                  <div>
                    时段：<b>{SESSION_PHASE_CN[auction.session_phase] || auction.session_phase}</b> · {auction.can_cancel_now ? '允许撤单' : '🔒 禁止撤单'}
                  </div>
                  <div>
                    磁吸状态：
                    <b className={auction.magnet_zone === 'LIMIT_UP_MAGNET' ? 'up' : auction.magnet_zone === 'LIMIT_DOWN_MAGNET' ? 'down' : 'muted'}>
                      {auction.magnet_zone === 'LIMIT_UP_MAGNET'
                        ? `涨停磁吸 (${(auction.magnet_intensity * 100).toFixed(0)}%)`
                        : auction.magnet_zone === 'LIMIT_DOWN_MAGNET'
                          ? `跌停磁吸 (${(auction.magnet_intensity * 100).toFixed(0)}%)`
                          : '正常无磁吸'}
                    </b>
                  </div>
                  <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{auction.summary}</div>
                </div>
              </div>
            )}

            {/* Real News Catalyst Injector */}
            <div className="money-card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                <b style={{ fontSize: 12.5 }}>突发消息催化演练 (板块共振)</b>
                <label style={{ fontSize: 11, display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer', color: '#555' }}>
                  <input
                    type="checkbox"
                    checked={propagateSector}
                    onChange={(e) => setPropagateSector(e.target.checked)}
                  />
                  传导同板块
                </label>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }}>
                {CATALYST_OPTIONS.map((c) => (
                  <button
                    key={c.key}
                    className={`ctrl-btn ${c.bull ? 'danger' : 'success'}`}
                    style={{ justifyContent: 'center', height: 26, fontSize: 11 }}
                    disabled={catBusy !== null}
                    onClick={() => handleInjectCatalyst(c.key, c.label)}
                  >
                    <Sparkles size={10} />
                    {catBusy === c.key ? '发布中...' : c.label}
                  </button>
                ))}
              </div>
            </div>

            {(attention || volProfile) && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>🔥 曝光被看见雷达 · 真实逐笔量能DNA</b>
                  {attention && (
                    <span className="tag-mini tag-up" style={{ fontWeight: 700 }}>
                      {attention.visibility_label} ({attention.attention_score.toFixed(0)})
                    </span>
                  )}
                </div>
                {attention && (
                  <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 5, fontSize: 10.5, marginBottom: 6 }}>
                    <div style={{ background: '#fff7e6', padding: '4px 6px', borderRadius: 4 }}>
                      <div className="muted">散户入场倍</div>
                      <b className="up">{attention.retail_entry_rate_mult.toFixed(2)}x</b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                      <div className="muted">FOMO情绪</div>
                      <b className={attention.retail_fomo_sentiment >= 0 ? 'up' : 'down'}>
                        {attention.retail_fomo_sentiment >= 0 ? '+' : ''}{(attention.retail_fomo_sentiment * 100).toFixed(0)}%
                      </b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                      <div className="muted">逐笔频次</div>
                      <b>{attention.effective_trades_per_min.toFixed(0)}笔/分</b>
                    </div>
                  </div>
                )}
                {volProfile && (
                  <div className="mono" style={{ fontSize: 10.5, color: '#444', background: '#f8fafc', padding: '5px 7px', borderRadius: 5, lineHeight: 1.55 }}>
                    <div>
                      分层 <b>{volProfile.cap_tier}</b> ({volProfile.float_cap_yi.toFixed(0)}亿) · 20日ADV <b>{fmtMoney(volProfile.adv_20d_rmb)}</b> · 实盘 <b>{volProfile.real_trades_per_min.toFixed(1)}笔/分</b>
                    </div>
                    <div>
                      真实手数分位: P25 <b>{volProfile.tick_lots_p25}</b> / 中位 <b>{volProfile.tick_lots_median}</b> / P75 <b>{volProfile.tick_lots_p75}</b> / P90 <b>{volProfile.tick_lots_p90}手</b>
                    </div>
                    <div>
                      散户单占比 <b>{volProfile.retail_trade_share_pct.toFixed(0)}%</b> · 大单占比 <b>{volProfile.big_trade_share_pct.toFixed(0)}%</b>
                      {volProfile.ths_hot_rank ? ` · 同花顺热榜 #${volProfile.ths_hot_rank}` : ''}
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}

        {/* ==================== SUB-TAB 3: CYQ CHIP DISTRIBUTION & SIM LHB ==================== */}
        {subTab === 'chips' && (
          <>
            {chips ? (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>筹码分布峰 (CYQ)</b>
                  <span className="tag-mini" style={{ background: '#e6f4ff', color: '#1677ff', fontWeight: 600 }}>
                    {chips.chip_regime}
                  </span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 5, fontSize: 11, marginBottom: 8 }} className="mono">
                  <div style={{ background: '#fff1f0', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">获利盘</div>
                    <b className="up">{chips.profit_ratio_pct.toFixed(1)}%</b>
                  </div>
                  <div style={{ background: '#f8f9fb', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">平均/主峰</div>
                    <b>{fmtNum(chips.avg_cost)} / {fmtNum(chips.peak_cost)}</b>
                  </div>
                  <div style={{ background: '#eef8f2', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted">90%集中度</div>
                    <b>{chips.concentration_90_pct.toFixed(1)}%</b>
                  </div>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 2, maxHeight: 165, overflowY: 'auto' }}>
                  {(() => {
                    const bins = [...chips.bins].reverse();
                    const maxPct = Math.max(0.01, ...bins.map((b) => b.pct));
                    return bins.map((b, idx) => (
                      <div key={idx} style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 10.5 }} className="mono">
                        <span style={{ width: 46, textAlign: 'right', color: '#666' }}>{b.price.toFixed(2)}</span>
                        <div style={{ flex: 1, height: 7, background: '#f3f4f6', borderRadius: 2, overflow: 'hidden' }}>
                          <div
                            style={{
                              width: `${Math.min(100, (b.pct / maxPct) * 100)}%`,
                              height: '100%',
                              background: b.is_profit ? '#ff4d4f' : '#4096ff',
                            }}
                          />
                        </div>
                        <span style={{ width: 34, color: '#888' }}>{b.pct.toFixed(1)}%</span>
                      </div>
                    ));
                  })()}
                </div>
                <div style={{ display: 'flex', gap: 5, marginTop: 6 }} className="mono">
                  <button
                    type="button"
                    onClick={() => {
                      onPickPrice?.(chips.support_level, 'BUY');
                      onNotify(`已将 CYQ 筹码支撑位 ¥${fmtNum(chips.support_level)} 填入买单委托`, 'ok');
                    }}
                    style={{
                      flex: 1,
                      padding: '4px 6px',
                      borderRadius: 4,
                      border: '1px solid #b7ebcf',
                      background: '#f2fbf7',
                      color: '#007a50',
                      fontSize: 10.5,
                      fontWeight: 700,
                      cursor: 'pointer',
                    }}
                    title="点击将筹码支撑位一键填入闪电买入限价单"
                  >
                    支 ¥{fmtNum(chips.support_level)} · 填买
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      onPickPrice?.(chips.resistance_level, 'SELL');
                      onNotify(`已将 CYQ 筹码压力位 ¥${fmtNum(chips.resistance_level)} 填入卖单委托`, 'ok');
                    }}
                    style={{
                      flex: 1,
                      padding: '4px 6px',
                      borderRadius: 4,
                      border: '1px solid #ffccc7',
                      background: '#fff5f5',
                      color: '#cf1322',
                      fontSize: 10.5,
                      fontWeight: 700,
                      cursor: 'pointer',
                    }}
                    title="点击将筹码压力位一键填入闪电卖出限价单"
                  >
                    压 ¥{fmtNum(chips.resistance_level)} · 填卖
                  </button>
                </div>
              </div>
            ) : (
              <div style={{ padding: 14, color: '#999', textAlign: 'center' }}>加载筹码分布...</div>
            )}

            {simLhb && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 5 }}>
                  <b style={{ fontSize: 13 }}>🐉 仿真龙虎榜 · 游资席位画像</b>
                  <span className={`tag-mini ${simLhb.qualified_for_lhb ? 'tag-board' : ''}`} style={{ background: simLhb.qualified_for_lhb ? '#fff1f0' : '#f5f5f5', color: simLhb.qualified_for_lhb ? '#ff2436' : '#888' }}>
                    {simLhb.qualified_for_lhb ? '已触发上榜' : '实时预估席位'}
                  </span>
                </div>
                {simLhb.qualify_reasons.length > 0 && (
                  <div style={{ fontSize: 11, color: '#cf1322', marginBottom: 5 }}>
                    上榜条件：{simLhb.qualify_reasons.join(' · ')}
                  </div>
                )}
                {/* 3-Way Net Flow Summary Strip */}
                <div className="mono" style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 4, marginBottom: 6, fontSize: 10 }}>
                  <div style={{ background: '#fff7f7', border: '1px solid #ffd6d6', borderRadius: 4, padding: '3px 5px', textAlign: 'center' }}>
                    <div style={{ color: '#888', fontSize: 9.5 }}>游资主力净额</div>
                    <b className={simLhb.hotmoney_net_rmb >= 0 ? 'up' : 'down'}>
                      {simLhb.hotmoney_net_rmb >= 0 ? '+' : ''}{fmtMoney(simLhb.hotmoney_net_rmb)}
                    </b>
                  </div>
                  <div style={{ background: '#f5f8ff', border: '1px solid #d6e4ff', borderRadius: 4, padding: '3px 5px', textAlign: 'center' }}>
                    <div style={{ color: '#888', fontSize: 9.5 }}>机构量化净额</div>
                    <b className={simLhb.institutional_net_rmb >= 0 ? 'up' : 'down'}>
                      {simLhb.institutional_net_rmb >= 0 ? '+' : ''}{fmtMoney(simLhb.institutional_net_rmb)}
                    </b>
                  </div>
                  <div style={{ background: '#fafafa', border: '1px solid #e8e8e8', borderRadius: 4, padding: '3px 5px', textAlign: 'center' }}>
                    <div style={{ color: '#888', fontSize: 9.5 }}>拉萨散户净额</div>
                    <b className={simLhb.retail_net_rmb >= 0 ? 'up' : 'down'}>
                      {simLhb.retail_net_rmb >= 0 ? '+' : ''}{fmtMoney(simLhb.retail_net_rmb)}
                    </b>
                  </div>
                </div>
                <div style={{ fontSize: 11.5, fontWeight: 700, color: '#ff2436', marginBottom: 3 }}>买入前五席位</div>
                {simLhb.top_buyers.slice(0, 5).map((s) => {
                  const tagColor =
                    s.seat_type === 'HOTMONEY' ? '#cf1322'
                    : s.seat_type === 'WHALE' ? '#d4380d'
                    : s.seat_type === 'INST' ? '#1677ff'
                    : s.seat_type === 'QUANT' ? '#722ed1'
                    : s.seat_type === 'USER' ? '#d46b08'
                    : '#666';
                  return (
                    <div
                      key={`b-${s.rank}`}
                      className="mono"
                      title={`${s.seat_name}${s.seat_style_tag ? ` · ${s.seat_style_tag}` : ''}${s.next_day_premium_hint ? ` (${s.next_day_premium_hint})` : ''}`}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 4,
                        fontSize: 10.5,
                        padding: '3px 4px',
                        borderRadius: 3,
                        background: s.is_user ? '#fff7e6' : 'transparent',
                        fontWeight: s.is_user ? 700 : 400,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0, flex: 1, overflow: 'hidden' }}>
                        <span style={{ color: '#888', flexShrink: 0 }}>买{s.rank}</span>
                        {s.seat_alias && (
                          <span
                            style={{
                              fontSize: 9.5,
                              fontWeight: 700,
                              padding: '0 4px',
                              borderRadius: 3,
                              background: `${tagColor}16`,
                              color: tagColor,
                              flexShrink: 0,
                            }}
                          >
                            {s.seat_alias}
                          </span>
                        )}
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: '#333' }}>
                          {s.seat_name}
                        </span>
                      </div>
                      <span className="up" style={{ flexShrink: 0, fontWeight: 600 }}>{fmtMoney(s.buy_rmb)}</span>
                    </div>
                  );
                })}
                <div style={{ fontSize: 11.5, fontWeight: 700, color: '#009c67', marginTop: 7, marginBottom: 3 }}>卖出前五席位</div>
                {simLhb.top_sellers.slice(0, 5).map((s) => {
                  const tagColor =
                    s.seat_type === 'HOTMONEY' ? '#cf1322'
                    : s.seat_type === 'WHALE' ? '#d4380d'
                    : s.seat_type === 'INST' ? '#1677ff'
                    : s.seat_type === 'QUANT' ? '#722ed1'
                    : s.seat_type === 'USER' ? '#d46b08'
                    : '#666';
                  return (
                    <div
                      key={`s-${s.rank}`}
                      className="mono"
                      title={`${s.seat_name}${s.seat_style_tag ? ` · ${s.seat_style_tag}` : ''}${s.next_day_premium_hint ? ` (${s.next_day_premium_hint})` : ''}`}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 4,
                        fontSize: 10.5,
                        padding: '3px 4px',
                        borderRadius: 3,
                        background: s.is_user ? '#fff7e6' : 'transparent',
                        fontWeight: s.is_user ? 700 : 400,
                      }}
                    >
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, minWidth: 0, flex: 1, overflow: 'hidden' }}>
                        <span style={{ color: '#888', flexShrink: 0 }}>卖{s.rank}</span>
                        {s.seat_alias && (
                          <span
                            style={{
                              fontSize: 9.5,
                              fontWeight: 700,
                              padding: '0 4px',
                              borderRadius: 3,
                              background: `${tagColor}16`,
                              color: tagColor,
                              flexShrink: 0,
                            }}
                          >
                            {s.seat_alias}
                          </span>
                        )}
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: '#333' }}>
                          {s.seat_name}
                        </span>
                      </div>
                      <span className="down" style={{ flexShrink: 0, fontWeight: 600 }}>{fmtMoney(s.sell_rmb)}</span>
                    </div>
                  );
                })}
                {/* Multi-Day Rolling Dragon-Tiger Seat History */}
                {simLhb.recent_history && simLhb.recent_history.length > 0 && (
                  <div style={{ marginTop: 8, paddingTop: 6, borderTop: '1px dashed #e6e8ef' }}>
                    <div style={{ fontSize: 11, fontWeight: 700, color: '#262626', marginBottom: 4 }}>
                      📅 近 {simLhb.recent_history.length} 日龙虎榜席位追踪
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
                      {simLhb.recent_history.slice(0, 5).map((h, i) => (
                        <div
                          key={`${h.trading_date}_${i}`}
                          className="mono"
                          style={{
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'space-between',
                            gap: 4,
                            fontSize: 10,
                            padding: '2.5px 5px',
                            borderRadius: 4,
                            background: h.qualified ? '#fff5f5' : '#fafafa',
                            border: h.qualified ? '1px solid #ffd6d6' : '1px solid #f0f0f0',
                          }}
                        >
                          <span style={{ color: '#666', flexShrink: 0 }}>{h.trading_date.slice(5)}</span>
                          <span className={h.change_pct >= 0 ? 'up' : 'down'} style={{ fontWeight: 700, width: 44, textAlign: 'right', flexShrink: 0 }}>
                            {h.change_pct >= 0 ? '+' : ''}{h.change_pct.toFixed(1)}%
                          </span>
                          <span
                            style={{
                              padding: '0 4px',
                              borderRadius: 3,
                              background: '#fff1f0',
                              color: '#cf1322',
                              fontWeight: 700,
                              fontSize: 9.5,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {h.top_buyer_alias || '主力'}
                          </span>
                          <span className={h.hotmoney_net_rmb >= 0 ? 'up' : 'down'} style={{ flexShrink: 0 }}>
                            游{h.hotmoney_net_rmb >= 0 ? '+' : ''}{fmtMoney(h.hotmoney_net_rmb)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}

            {simFlow && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>💰 仿真盘实时四层资金博弈</b>
                  <span className="tag-mini tag-board" style={{ fontWeight: 700 }}>{simFlow.flow_pattern}</span>
                </div>
                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5, fontSize: 11, marginBottom: 6 }}>
                  <div style={{ background: '#fffaf9', border: '1px solid #ffccc7', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>主力净额(超大+大单)</div>
                    <b className={simFlow.main_net_rmb >= 0 ? 'up' : 'down'}>
                      {simFlow.main_net_rmb >= 0 ? '+' : ''}{fmtMoney(simFlow.main_net_rmb)} ({simFlow.main_net_pct >= 0 ? '+' : ''}{simFlow.main_net_pct.toFixed(1)}%)
                    </b>
                  </div>
                  <div style={{ background: '#f6fffa', border: '1px solid #b7ebcf', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>散户净额(中+小单)</div>
                    <b className={simFlow.retail_net_rmb >= 0 ? 'up' : 'down'}>
                      {simFlow.retail_net_rmb >= 0 ? '+' : ''}{fmtMoney(simFlow.retail_net_rmb)} ({simFlow.retail_net_pct >= 0 ? '+' : ''}{simFlow.retail_net_pct.toFixed(1)}%)
                    </b>
                  </div>
                </div>
                <div className="mono" style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 4, fontSize: 10, textAlign: 'center', marginBottom: 5 }}>
                  {[
                    ['超大单', simFlow.super_large_net_rmb],
                    ['大单', simFlow.large_net_rmb],
                    ['中单', simFlow.medium_net_rmb],
                    ['小单', simFlow.small_net_rmb],
                  ].map(([lbl, v]) => (
                    <div key={lbl as string} style={{ background: '#f8f9fb', padding: '3px 2px', borderRadius: 3 }}>
                      <div className="muted">{lbl as string}</div>
                      <b className={(v as number) >= 0 ? 'up' : 'down'}>
                        {(v as number) >= 0 ? '+' : ''}{fmtMoney(v as number)}
                      </b>
                    </div>
                  ))}
                </div>
                <div className="muted" style={{ fontSize: 10.5 }}>{simFlow.summary}</div>
              </div>
            )}
          </>
        )}

        {/* ==================== SUB-TAB 4: ORDERFLOW FOOTPRINT, MTF CONFLUENCE, KEY LEVELS & PATTERNS ==================== */}
        {subTab === 'footprint' && (
          <>
            {footprint && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>订单流足迹图 (Footprint)</b>
                  <span
                    className="tag-mini"
                    style={{
                      background: footprint.cvd_divergence === 'BULLISH_ABSORPTION' ? '#fff1f0' : footprint.cvd_divergence === 'BEARISH_EXHAUSTION' ? '#e6f7ee' : '#f5f5f5',
                      color: footprint.cvd_divergence === 'BULLISH_ABSORPTION' ? '#cf1322' : footprint.cvd_divergence === 'BEARISH_EXHAUSTION' ? '#009c67' : '#666',
                    }}
                  >
                    {footprint.cvd_divergence === 'BULLISH_ABSORPTION' ? '底背离吸筹' : footprint.cvd_divergence === 'BEARISH_EXHAUSTION' ? '顶背离滞涨' : '量价同步'}
                  </span>
                </div>
                <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 5, fontSize: 11, marginBottom: 6 }}>
                  <button
                    type="button"
                    onClick={() => {
                      onPickPrice?.(footprint.poc_price, 'BUY');
                      onNotify(`已将订单流主控峰 POC ¥${fmtNum(footprint.poc_price)} 填入限价委托`, 'ok');
                    }}
                    style={{
                      background: '#fff7f0',
                      border: '1px solid #ffd8bf',
                      padding: '4px 6px',
                      borderRadius: 4,
                      textAlign: 'left',
                      cursor: 'pointer',
                    }}
                    title="点击将成交量主控峰 POC 价位一键填入委托单"
                  >
                    <div className="muted" style={{ fontSize: 10 }}>主控峰 POC ↗</div>
                    <b style={{ color: '#d4380d' }}>¥{fmtNum(footprint.poc_price)}</b>
                  </button>
                  <div style={{ background: '#fafbfc', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>70%价值区 (点击填价)</div>
                    <div style={{ display: 'flex', gap: 3, alignItems: 'center' }}>
                      <button
                        type="button"
                        onClick={() => {
                          onPickPrice?.(footprint.val_price, 'BUY');
                          onNotify(`已将价值区下沿 VAL ¥${fmtNum(footprint.val_price)} 填入买单`, 'ok');
                        }}
                        style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#007a50', fontSize: 11 }}
                        title="点击将 VAL 价值区下沿填入低吸买单"
                      >
                        {fmtNum(footprint.val_price)}
                      </button>
                      <span className="muted">-</span>
                      <button
                        type="button"
                        onClick={() => {
                          onPickPrice?.(footprint.vah_price, 'SELL');
                          onNotify(`已将价值区上沿 VAH ¥${fmtNum(footprint.vah_price)} 填入卖单`, 'ok');
                        }}
                        style={{ border: 'none', background: 'transparent', padding: 0, cursor: 'pointer', fontWeight: 700, color: '#cf1322', fontSize: 11 }}
                        title="点击将 VAH 价值区上沿填入高抛卖单"
                      >
                        {fmtNum(footprint.vah_price)}
                      </button>
                    </div>
                  </div>
                  <div style={{ background: '#fafbfc', padding: '4px 6px', borderRadius: 4 }}>
                    <div className="muted" style={{ fontSize: 10 }}>净Delta</div>
                    <b className={footprint.cumulative_delta_lots >= 0 ? 'up' : 'down'}>
                      {footprint.cumulative_delta_lots >= 0 ? '+' : ''}{footprint.cumulative_delta_lots}手
                    </b>
                  </div>
                </div>
                <div style={{ fontSize: 11, color: '#555', marginBottom: 6 }}>{footprint.orderflow_summary}</div>
                {(() => {
                  const lvls = footprint.levels.slice(0, 8);
                  const maxTot = Math.max(1, ...lvls.map((l) => l.total_lots));
                  return (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }} className="mono">
                      {lvls.map((lv) => {
                        const buyW = Math.round((lv.buy_lots / maxTot) * 100);
                        const sellW = Math.round((lv.sell_lots / maxTot) * 100);
                        const isPoc = Math.abs(lv.price - footprint.poc_price) < 0.005;
                        return (
                          <div
                            key={lv.price}
                            onClick={() => {
                              onPickPrice?.(lv.price, lv.delta_lots >= 0 ? 'BUY' : 'SELL');
                              onNotify(`已将足迹价位 ¥${fmtNum(lv.price)} 填入限价委托`, 'ok');
                            }}
                            title={`点击将 ¥${fmtNum(lv.price)} 填入限价单 · 主买 ${lv.buy_lots}手 / 主卖 ${lv.sell_lots}手`}
                            style={{ display: 'grid', gridTemplateColumns: '48px 1fr 56px', alignItems: 'center', gap: 4, fontSize: 10.5, cursor: 'pointer', padding: '1px 2px', borderRadius: 3 }}
                          >
                            <span style={{ fontWeight: isPoc ? 800 : 500, color: isPoc ? '#fa541c' : '#333' }}>
                              {fmtNum(lv.price)}{isPoc ? '★' : ''}
                            </span>
                            <div style={{ display: 'flex', height: 8, background: '#f2f3f5', borderRadius: 3, overflow: 'hidden' }}>
                              <div style={{ width: `${buyW}%`, background: '#ff4d4f' }} title={`主买 ${lv.buy_lots}手`} />
                              <div style={{ width: `${sellW}%`, background: '#00a86b' }} title={`主卖 ${lv.sell_lots}手`} />
                            </div>
                            <span style={{ textAlign: 'right', fontWeight: 600 }} className={lv.delta_lots >= 0 ? 'up' : 'down'}>
                              {lv.delta_lots >= 0 ? '+' : ''}{lv.delta_lots}
                              {lv.imbalance_flag === 'BUY_IMBALANCE' ? '🔥' : lv.imbalance_flag === 'SELL_IMBALANCE' ? '❄' : ''}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  );
                })()}
              </div>
            )}

            {mtf && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>多周期技术共振 (MTF)</b>
                  <span className={`mono ${mtf.confluence_score >= 0 ? 'up' : 'down'}`} style={{ fontWeight: 800, fontSize: 12 }}>
                    {mtf.confluence_score >= 0 ? '+' : ''}{mtf.confluence_score.toFixed(0)} · {mtf.overall_verdict}
                  </span>
                </div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 5 }} className="mono">
                  {mtf.timeframes.map((tf) => {
                    const isBull = tf.trend_bias === 'STRONG_BULL' || tf.trend_bias === 'BULL';
                    const isBear = tf.trend_bias === 'STRONG_BEAR' || tf.trend_bias === 'BEAR';
                    return (
                      <div key={tf.period} style={{ border: '1px solid #f0f0f0', borderRadius: 5, padding: '5px 7px', background: '#fafbfc', fontSize: 11 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                          <b>{tf.period}</b>
                          <span className={isBull ? 'up' : isBear ? 'down' : 'muted'} style={{ fontWeight: 700 }}>
                            {TREND_BIAS_CN[tf.trend_bias] || tf.trend_bias}
                          </span>
                        </div>
                        <div className="muted" style={{ fontSize: 10, marginTop: 2 }}>
                          RSI {tf.rsi_14.toFixed(0)} · MACD {tf.macd_hist >= 0 ? '+' : ''}{tf.macd_hist.toFixed(3)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {keyLevels && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>关键阻力支撑 · VWAP带</b>
                  {keyLevels.reward_risk_ratio != null && (
                    <span className="tag-mini tag-board mono">盈亏比 {keyLevels.reward_risk_ratio.toFixed(2)}</span>
                  )}
                </div>
                <div className="mono muted" style={{ fontSize: 10.5, marginBottom: 6 }}>
                  VWAP ¥{fmtNum(keyLevels.vwap)} (Z={keyLevels.vwap_zscore >= 0 ? '+' : ''}{keyLevels.vwap_zscore.toFixed(2)}σ · ±1σ {fmtNum(keyLevels.vwap_lower_1s)}~{fmtNum(keyLevels.vwap_upper_1s)})
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }} className="mono">
                  {keyLevels.resistances.slice(0, 3).map((lv, idx) => (
                    <div key={`r-${idx}`} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 4, fontSize: 10.5, padding: '3px 5px', background: '#fff7f6', border: '1px solid #ffebe8', borderRadius: 4 }}>
                      <span className="up" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }} title={lv.label}>
                        阻 {lv.label}
                      </span>
                      <span style={{ flexShrink: 0 }}>
                        <b>¥{fmtNum(lv.price)}</b> <span className="muted">(+{lv.distance_pct.toFixed(1)}%)</span>
                      </span>
                      <div style={{ display: 'inline-flex', gap: 3, flexShrink: 0 }}>
                        <button
                          type="button"
                          onClick={() => {
                            onPickPrice?.(lv.price, 'SELL');
                            onNotify(`已将阻力位 ${lv.label} ¥${fmtNum(lv.price)} 填入限价卖单`, 'ok');
                          }}
                          style={{
                            border: '1px solid #ffa39e',
                            background: '#ffffff',
                            color: '#cf1322',
                            borderRadius: 3,
                            padding: '0 5px',
                            height: 18,
                            fontSize: 10,
                            fontWeight: 700,
                            cursor: 'pointer',
                          }}
                          title={`按阻力位 ¥${fmtNum(lv.price)} 预填限价止盈卖单`}
                        >
                          卖
                        </button>
                        <button
                          type="button"
                          onClick={() => handleQuickLevelAlert(lv.price, 'PRICE_GTE', lv.label)}
                          style={{
                            border: '1px solid #ffd591',
                            background: '#fffbe6',
                            color: '#ad6800',
                            borderRadius: 3,
                            padding: '0 4px',
                            height: 18,
                            display: 'inline-flex',
                            alignItems: 'center',
                            cursor: 'pointer',
                          }}
                          title={`一键设置上破 ${lv.label} ¥${fmtNum(lv.price)} 价格预警`}
                        >
                          <Bell size={10} />
                        </button>
                      </div>
                    </div>
                  ))}
                  {keyLevels.supports.slice(0, 3).map((lv, idx) => (
                    <div key={`s-${idx}`} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 4, fontSize: 10.5, padding: '3px 5px', background: '#f2fbf7', border: '1px solid #d9f7e8', borderRadius: 4 }}>
                      <span className="down" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }} title={lv.label}>
                        支 {lv.label}
                      </span>
                      <span style={{ flexShrink: 0 }}>
                        <b>¥{fmtNum(lv.price)}</b> <span className="muted">({lv.distance_pct.toFixed(1)}%)</span>
                      </span>
                      <div style={{ display: 'inline-flex', gap: 3, flexShrink: 0 }}>
                        <button
                          type="button"
                          onClick={() => {
                            onPickPrice?.(lv.price, 'BUY');
                            onNotify(`已将支撑位 ${lv.label} ¥${fmtNum(lv.price)} 填入限价买单`, 'ok');
                          }}
                          style={{
                            border: '1px solid #87e8de',
                            background: '#ffffff',
                            color: '#007a50',
                            borderRadius: 3,
                            padding: '0 5px',
                            height: 18,
                            fontSize: 10,
                            fontWeight: 700,
                            cursor: 'pointer',
                          }}
                          title={`按支撑位 ¥${fmtNum(lv.price)} 预填限价低吸买单`}
                        >
                          买
                        </button>
                        <button
                          type="button"
                          onClick={() => handleQuickLevelAlert(lv.price, 'PRICE_LTE', lv.label)}
                          style={{
                            border: '1px solid #ffd591',
                            background: '#fffbe6',
                            color: '#ad6800',
                            borderRadius: 3,
                            padding: '0 4px',
                            height: 18,
                            display: 'inline-flex',
                            alignItems: 'center',
                            cursor: 'pointer',
                          }}
                          title={`一键设置下破 ${lv.label} ¥${fmtNum(lv.price)} 止损预警`}
                        >
                          <Bell size={10} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {patterns && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 13 }}>经典 K 线形态扫描</b>
                  <span className={`tag-mini ${patterns.net_bias === 'BULLISH' ? 'tag-up' : ''}`}>
                    多{patterns.bullish_count} / 空{patterns.bearish_count}
                  </span>
                </div>
                {patterns.patterns.length === 0 ? (
                  <div className="muted" style={{ fontSize: 11 }}>近期日K未触发显著经典反转/突破形态</div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {patterns.patterns.slice(0, 5).map((pt, idx) => (
                      <div key={`${pt.pattern_code}-${idx}`} style={{ border: '1px solid #f0f0f0', borderRadius: 4, padding: '4px 7px', fontSize: 11 }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between' }} className="mono">
                          <b className={pt.direction === 'BULLISH' ? 'up' : pt.direction === 'BEARISH' ? 'down' : ''}>{pt.pattern_cn}</b>
                          <span className="muted">{pt.date} · 置信{Math.round(pt.confidence > 1 ? pt.confidence : pt.confidence * 100)}%</span>
                        </div>
                        <div style={{ color: '#666', fontSize: 10.5, marginTop: 2 }}>{pt.rationale}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {(microDiag || stockRegime || quantFac) && (
              <div className="money-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                  <b style={{ fontSize: 12.5 }}>🔬 机构微结构 · 状态机 · 25因子体检</b>
                  {stockRegime && (
                    <span className="tag-mini tag-board" style={{ fontWeight: 700 }}>
                      {stockRegime.regime_cn}
                    </span>
                  )}
                </div>
                {microDiag && (
                  <div className="mono" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 4, fontSize: 10.5, marginBottom: 6 }}>
                    <div style={{ background: '#f8f9fb', padding: '4px 5px', borderRadius: 4 }}>
                      <div className="muted">微价 / 价差</div>
                      <b>¥{fmtNum(microDiag.microprice)} · {microDiag.spread_bps.toFixed(1)}bp</b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '4px 5px', borderRadius: 4 }}>
                      <div className="muted">L5 OBI / VPIN</div>
                      <b className={microDiag.obi_l5 >= 0 ? 'up' : 'down'}>
                        {(microDiag.obi_l5 * 100).toFixed(0)}% / {(microDiag.vpin_toxicity * 100).toFixed(0)}%
                      </b>
                    </div>
                    <div style={{ background: '#f8f9fb', padding: '4px 5px', borderRadius: 4 }}>
                      <div className="muted">1%容量 / 主买比</div>
                      <b>{fmtMoney(microDiag.band_1pct_rmb)} · {microDiag.aggressive_buy_ratio_pct.toFixed(0)}%</b>
                    </div>
                  </div>
                )}
                {stockRegime && (
                  <div className="mono" style={{ fontSize: 10.5, background: '#f5f9ff', padding: '5px 7px', borderRadius: 4, marginBottom: 6, lineHeight: 1.5 }}>
                    <div>
                      Hurst <b>{stockRegime.hurst_exponent.toFixed(2)}</b> · ADX14 <b>{stockRegime.adx_14.toFixed(1)}</b> (+DI {stockRegime.plus_di_14.toFixed(0)}/-DI {stockRegime.minus_di_14.toFixed(0)}) · 波动 <b>{VOL_REGIME_CN[stockRegime.vol_regime] || stockRegime.vol_regime}</b>
                    </div>
                    <div style={{ color: '#0958d9' }}>策略建议：{stockRegime.recommended_strategy}</div>
                  </div>
                )}
                {quantFac && (
                  <div className="mono" style={{ fontSize: 10.5, color: '#444', lineHeight: 1.5 }}>
                    Alpha <b>{quantFac.composite_alpha_score.toFixed(1)}</b> ({MA_ALIGN_CN[quantFac.ma_alignment]?.text || quantFac.ma_alignment}) · RSI14 <b>{quantFac.rsi_14.toFixed(1)}</b> · BOLL Z <b>{quantFac.boll_zscore.toFixed(2)}</b> · ATR <b>{quantFac.atr_pct.toFixed(2)}%</b> · Amihud <b>{quantFac.amihud_illiquidity.toFixed(4)}</b>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
};
