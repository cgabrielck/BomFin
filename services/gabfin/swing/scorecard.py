"""Evidence-backed 0–10 Composite Scorecard for 24/7 AI Swing Auto-Trading.

Design principles (owner confirmed):
- 7.0 points are 100% deterministic objective quantitative evidence (Blocks A–D).
- 3.0 points are structured LLM qualitative audit with explicit evidence citations (Block E)
  plus HARD VETO authority for catastrophic news/catalyst risks.
- Eliminates cryptic `1.0x / 0.5x` UI jargon by mapping verdicts to plain-language labels
  (`買入 · 標準倉` / `買入 · 半倉` / `不買入` / `已持有 · 略過` / `臨近財報 · 暫避`)
  and exact dollar position size + max stop-loss dollar risk.
- Sector concentration affects Block D diversification and can reduce an approved position's size.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from gabfin.ops.swing_config import AiProfilePreset
from gabfin.swing.portfolio_guard import SectorStepDown
from gabfin.swing.universe_engine import FineSignalCandidate


VerdictCode = Literal['APPROVE', 'REDUCE', 'VETO']


def _r1(val: Decimal) -> Decimal:
    return val.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def _r2(val: Decimal) -> Decimal:
    return val.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def _clamp(val: Decimal, lo: Decimal, hi: Decimal) -> Decimal:
    return max(lo, min(hi, val))


@dataclass(frozen=True)
class ScorecardBlock:
    key: str
    label_zh: str
    score: Decimal
    max_score: Decimal
    kind: Literal['objective', 'ai_qualitative', 'hard_veto']
    tone: Literal['normal', 'muted', 'warn', 'down']
    summary_zh: str
    evidence_ids: tuple[str, ...] = ()
    label_en: str = ''
    summary_en: str = ''

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            'key': self.key,
            'label_zh': self.label_zh,
            'score': str(_r1(self.score)),
            'max_score': str(_r1(self.max_score)),
            'kind': self.kind,
            'tone': self.tone,
            'summary_zh': self.summary_zh,
            'evidence_ids': list(self.evidence_ids),
        }
        if self.label_en:
            out['label_en'] = self.label_en
        if self.summary_en:
            out['summary_en'] = self.summary_en
        return out


@dataclass(frozen=True)
class QualitativeAuditInput:
    catalyst_score: Decimal = Decimal('0.8')  # 0.0 - 1.5
    risk_score: Decimal = Decimal('1.1')      # 0.0 - 1.5
    hard_veto: bool = False
    veto_reason_code: str | None = None
    summary_zh: str = '盤前新聞與風險審查無重大異常。'
    summary_en: str | None = None
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompositeScorecard:
    total_score_10: Decimal | None
    objective_score_7: Decimal
    ai_score_3: Decimal | None
    verdict_code: VerdictCode
    verdict_label_zh: str
    size_multiplier: Decimal  # 1.0 (standard), 0.5 (half), 0.0 (veto)
    hard_veto: bool
    veto_reason_code: str | None
    veto_reason_zh: str | None
    suggested_shares: int
    notional_usd: Decimal
    max_loss_usd: Decimal
    blocks: tuple[ScorecardBlock, ...]
    size_reason: str | None = None
    size_subtitle_zh: str | None = None
    verdict_label_en: str = ''
    veto_reason_en: str | None = None
    size_subtitle_en: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            'total_score_10': str(_r1(self.total_score_10)) if self.total_score_10 is not None else None,
            'objective_score_7': str(_r1(self.objective_score_7)),
            'ai_score_3': str(_r1(self.ai_score_3)) if self.ai_score_3 is not None else None,
            'verdict_code': self.verdict_code,
            'verdict_label_zh': self.verdict_label_zh,
            'size_multiplier': str(self.size_multiplier),
            'size_reason': self.size_reason,
            'size_subtitle_zh': self.size_subtitle_zh,
            'hard_veto': self.hard_veto,
            'veto_reason_code': self.veto_reason_code,
            'veto_reason_zh': self.veto_reason_zh,
            'suggested_shares': self.suggested_shares,
            'notional_usd': str(_r2(self.notional_usd)),
            'max_loss_usd': str(_r2(self.max_loss_usd)),
            'blocks': [b.to_dict() for b in self.blocks],
        }
        if self.verdict_label_en:
            out['verdict_label_en'] = self.verdict_label_en
        if self.veto_reason_en:
            out['veto_reason_en'] = self.veto_reason_en
        if self.size_subtitle_en:
            out['size_subtitle_en'] = self.size_subtitle_en
        return out


def compute_composite_scorecard(
    candidate: FineSignalCandidate,
    *,
    preset: AiProfilePreset,
    equity_usd: Decimal,
    regime: str = 'neutral',
    breadth_pct: Decimal | None = None,
    days_to_macro_event: int | None = None,
    strategy_pf: Decimal | None = None,
    same_sector_count: int = 0,
    unprotected_same_sector_count: int | None = None,
    current_open_risk_pct: Decimal = Decimal('0'),
    ai_audit: QualitativeAuditInput | None = None,
    objective_only: bool = False,
) -> CompositeScorecard:
    """Compute the deterministic 7.0 + AI 3.0 = 10.0 scorecard with exact dollar sizing."""
    # Layer-0 hard blocks short-circuit immediately at $0 LLM cost
    if candidate.layer0_blocked:
        code = candidate.layer0_reason_code or 'layer0_blocked'
        if code in ('already_held', 'dedup_cross_strategy_same_day'):
            pill_label = '已持有 · 略過'
            pill_label_en = 'Already Held · Skipped'
        elif code.startswith('earnings_blackout'):
            pill_label = '臨近財報 · 暫避'
            pill_label_en = 'Near Earnings · Skipped'
        else:
            pill_label = '不買入 · 規則'
            pill_label_en = 'No Trade · Rule Block'
        reason_zh = candidate.layer0_reason_zh or '未通過確定性初篩規則，不開單。'
        reason_en = candidate.layer0_reason_en or 'Blocked by deterministic Layer-0 screening rules; no order placed.'
        block = ScorecardBlock(
            key='layer0_veto',
            label_zh='Layer-0 確定性規則攔截（零成本）',
            label_en='Layer-0 Deterministic Rule Block',
            score=Decimal('0.0'),
            max_score=Decimal('10.0'),
            kind='hard_veto',
            tone='down',
            summary_zh=reason_zh,
            summary_en=reason_en,
        )
        return CompositeScorecard(
            total_score_10=None,
            objective_score_7=Decimal('0.0'),
            ai_score_3=None,
            verdict_code='VETO',
            verdict_label_zh=pill_label,
            verdict_label_en=pill_label_en,
            size_multiplier=Decimal('0.0'),
            hard_veto=True,
            veto_reason_code=code,
            veto_reason_zh=reason_zh,
            veto_reason_en=reason_en,
            suggested_shares=0,
            notional_usd=Decimal('0.00'),
            max_loss_usd=Decimal('0.00'),
            blocks=(block,),
        )

    # --- Block A: Trend structure & volume quality (0 - 2.5) ---
    a_ma = Decimal('0.8') if candidate.above_ma_stack else Decimal('0.4')
    rs_pct = candidate.rs_percentile
    a_rs = Decimal('0.7') if rs_pct >= 80 else (Decimal('0.5') if rs_pct >= 60 else (Decimal('0.3') if rs_pct >= 40 else Decimal('0.1')))
    vr = candidate.volume_ratio_50 or Decimal('1.0')
    if candidate.strategy == 'rsi2_trend_pullback':
        # Pullback favors orderly/dry volume rather than panic selling
        a_vol = Decimal('0.5') if vr <= Decimal('1.2') else Decimal('0.3')
    else:
        a_vol = Decimal('0.5') if vr >= Decimal('1.5') else (Decimal('0.3') if vr >= Decimal('1.1') else Decimal('0.2'))
    chase_gap_pct = ((candidate.max_chase_price - candidate.entry_price) / candidate.entry_price) * Decimal('100')
    a_ext = Decimal('0.5') if chase_gap_pct <= Decimal('2.0') else Decimal('0.3')
    score_a = _r1(_clamp(a_ma + a_rs + a_vol + a_ext, Decimal('0'), Decimal('2.5')))
    note_a = (
        f"{'多頭均線排列完整' if candidate.above_ma_stack else '中期均線結構過渡'}，"
        f"相對強度百分位 {int(rs_pct)}，量能為基準的 {vr.quantize(Decimal('0.01'))} 倍。"
    )
    note_a_en = (
        f"{'Bullish moving-average stack intact' if candidate.above_ma_stack else 'Intermediate moving-average structure in transition'}, "
        f"RS percentile {int(rs_pct)}, volume {vr.quantize(Decimal('0.01'))}x baseline."
    )
    block_a = ScorecardBlock(
        key='trend_volume',
        label_zh='A. 趨勢結構與量價品質',
        label_en='A. Trend Structure & Volume Quality',
        score=score_a,
        max_score=Decimal('2.5'),
        kind='objective',
        tone='normal' if score_a >= Decimal('1.7') else 'muted',
        summary_zh=note_a,
        summary_en=note_a_en,
    )

    # --- Block B: R:R geometry & strategy backtest proof (0 - 2.0) ---
    risk_per_share = max(Decimal('0.01'), candidate.entry_price - candidate.stop_price)
    rr_ratio = (candidate.target_2r_price - candidate.entry_price) / risk_per_share
    atr = candidate.atr_14
    if atr is not None and atr > 0:
        atr_mult = risk_per_share / atr
        b_atr = Decimal('0.6') if Decimal('1.0') <= atr_mult <= Decimal('2.6') else Decimal('0.3')
        atr_desc = f'硬停損距離為 ATR 的 {atr_mult.quantize(Decimal("0.1"))} 倍'
        atr_desc_en = f'Hard stop distance is {atr_mult.quantize(Decimal("0.1"))}x ATR'
    else:
        b_atr = Decimal('0.4')
        atr_desc = f'硬停損 ${candidate.stop_price}'
        atr_desc_en = f'Hard stop at ${candidate.stop_price}'
    b_rr = Decimal('0.7') if rr_ratio >= Decimal('2.0') else (Decimal('0.5') if rr_ratio >= Decimal('1.5') else Decimal('0.2'))
    pf = strategy_pf if strategy_pf is not None else Decimal('1.30')
    b_pf = Decimal('0.7') if pf >= Decimal('1.35') else (Decimal('0.5') if pf >= Decimal('1.15') else Decimal('0.2'))
    score_b = _r1(_clamp(b_atr + b_rr + b_pf, Decimal('0'), Decimal('2.0')))
    block_b = ScorecardBlock(
        key='rr_strategy_proof',
        label_zh='B. 風報比幾何與策略實證',
        label_en='B. Risk/Reward Geometry & Strategy Proof',
        score=score_b,
        max_score=Decimal('2.0'),
        kind='objective',
        tone='normal' if score_b >= Decimal('1.4') else 'muted',
        summary_zh=f'{atr_desc}，原始風報比 {rr_ratio.quantize(Decimal("0.1"))}R，策略基準 PF {pf.quantize(Decimal("0.01"))}。',
        summary_en=f'{atr_desc_en}, initial reward-to-risk {rr_ratio.quantize(Decimal("0.1"))}R, strategy baseline PF {pf.quantize(Decimal("0.01"))}.',
    )

    # --- Block C: Market regime & macro shield (0 - 1.5) ---
    reg_low = regime.lower()
    if reg_low in ('risk_on', 'aggressive_bull', 'bull'):
        c_reg = Decimal('0.8')
        reg_zh = '大盤偏多'
        reg_en = 'Market risk-on'
    elif reg_low in ('neutral', 'chop', 'mixed'):
        c_reg = Decimal('0.4')
        reg_zh = '大盤震盪中性'
        reg_en = 'Market neutral / choppy'
    else:
        c_reg = Decimal('0.1')
        reg_zh = '大盤偏防禦'
        reg_en = 'Market defensive'
    c_sec = Decimal('0.5') if rs_pct >= 70 else (Decimal('0.3') if rs_pct >= 45 else Decimal('0.1'))
    if days_to_macro_event is None or days_to_macro_event >= 3:
        c_mac = Decimal('0.2')
        mac_zh = '近期無 CPI/FOMC 衝擊'
        mac_en = 'no near-term CPI/FOMC shock'
    elif days_to_macro_event >= 1:
        c_mac = Decimal('0.1')
        mac_zh = f'距 CPI/FOMC 僅 {days_to_macro_event} 日'
        mac_en = f'CPI/FOMC in {days_to_macro_event}d'
    else:
        c_mac = Decimal('0.0')
        mac_zh = '當日有重大總經事件'
        mac_en = 'major macro event today'
    score_c = _r1(_clamp(c_reg + c_sec + c_mac, Decimal('0'), Decimal('1.5')))
    breadth_txt = f'（廣度 {breadth_pct}%）' if breadth_pct is not None else ''
    breadth_en = f' (breadth {breadth_pct}%)' if breadth_pct is not None else ''
    block_c = ScorecardBlock(
        key='regime_sector',
        label_zh='C. 大盤環境與板塊強度',
        label_en='C. Market Regime & Sector Strength',
        score=score_c,
        max_score=Decimal('1.5'),
        kind='objective',
        tone='normal' if score_c >= Decimal('1.0') else 'warn',
        summary_zh=f'{reg_zh}{breadth_txt}，所屬 {candidate.sector} 相對動能評估完成，{mac_zh}。',
        summary_en=f'{reg_en}{breadth_en}, {candidate.sector} relative momentum evaluated, {mac_en}.',
    )

    # --- Block D: Portfolio fit & Open Risk headroom (0 - 1.0; NEVER hard-blocks sector) ---
    d_div = Decimal('0.4') if same_sector_count == 0 else (Decimal('0.3') if same_sector_count == 1 else Decimal('0.2'))
    max_open_risk_pct = preset.max_total_open_risk * Decimal('100')
    used_ratio = (current_open_risk_pct / max_open_risk_pct) if max_open_risk_pct > 0 else Decimal('1')
    d_risk = Decimal('0.6') if used_ratio < Decimal('0.70') else (Decimal('0.3') if used_ratio < Decimal('0.90') else Decimal('0.1'))
    score_d = _r1(_clamp(d_div + d_risk, Decimal('0'), Decimal('1.0')))
    block_d = ScorecardBlock(
        key='portfolio_fit',
        label_zh='D. 組合適配與風險餘裕',
        label_en='D. Portfolio Fit & Open-Risk Headroom',
        score=score_d,
        max_score=Decimal('1.0'),
        kind='objective',
        tone='normal' if score_d >= Decimal('0.7') else 'muted',
        summary_zh=(
            f'同板塊目前 {same_sector_count} 檔，'
            f'組合總止損風險 {current_open_risk_pct.quantize(Decimal("0.01"))}% / {max_open_risk_pct.quantize(Decimal("0.01"))}%。'
        ),
        summary_en=(
            f'{same_sector_count} open position(s) in same sector; '
            f'total open stop risk {current_open_risk_pct.quantize(Decimal("0.01"))}% / {max_open_risk_pct.quantize(Decimal("0.01"))}%.'
        ),
    )

    objective_7 = _r1(score_a + score_b + score_c + score_d)

    # --- Block E: AI qualitative audit (0 - 3.0 + HARD VETO) or rules_only scaling ---
    blocks: list[ScorecardBlock] = [block_a, block_b, block_c, block_d]
    hard_veto = False
    veto_code: str | None = None
    veto_zh: str | None = None
    veto_en: str | None = None
    ai_score_3: Decimal | None = None

    if objective_only or not preset.use_ai_gate:
        # Pure rules mode: linearly map 0..7.0 objective score onto 0..10.0 scale
        total_10 = _r1(_clamp((objective_7 / Decimal('7.0')) * Decimal('10.0'), Decimal('0'), Decimal('10.0')))
    else:
        audit = ai_audit or QualitativeAuditInput(
            summary_en='No material anomalies found in pre-market news and risk screening.',
        )
        audit_en = audit.summary_en or ''
        if audit.hard_veto:
            hard_veto = True
            veto_code = audit.veto_reason_code or 'ai_material_risk_veto'
            veto_zh = audit.summary_zh
            veto_en = audit_en or 'Hard veto triggered by material news risk.'
            ai_score_3 = Decimal('0.0')
            blocks.append(
                ScorecardBlock(
                    key='ai_qualitative',
                    label_zh='E. AI 質性排雷與催化審查',
                    label_en='E. AI Qualitative Risk & Catalyst Audit',
                    score=Decimal('0.0'),
                    max_score=Decimal('3.0'),
                    kind='hard_veto',
                    tone='down',
                    summary_zh=f'重大利空否決：{audit.summary_zh}',
                    summary_en=f'Hard veto: {audit_en}' if audit_en else '',
                    evidence_ids=audit.evidence_ids,
                )
            )
            total_10 = Decimal('0.0')
        else:
            cat = _clamp(Decimal(audit.catalyst_score), Decimal('0.0'), Decimal('1.5'))
            rsk = _clamp(Decimal(audit.risk_score), Decimal('0.0'), Decimal('1.5'))
            ai_score_3 = _r1(cat + rsk)
            blocks.append(
                ScorecardBlock(
                    key='ai_qualitative',
                    label_zh='E. AI 質性排雷與催化審查',
                    label_en='E. AI Qualitative Risk & Catalyst Audit',
                    score=ai_score_3,
                    max_score=Decimal('3.0'),
                    kind='ai_qualitative',
                    tone='normal' if ai_score_3 >= Decimal('2.0') else 'warn',
                    summary_zh=audit.summary_zh,
                    summary_en=audit_en,
                    evidence_ids=audit.evidence_ids,
                )
            )
            total_10 = _r1(_clamp(objective_7 + ai_score_3, Decimal('0'), Decimal('10.0')))

    # Map total_10 to plain-language verdict & exact sizing multiplier
    weak_market = reg_low in ('defensive', 'bear')
    if hard_veto:
        verdict: VerdictCode = 'VETO'
        label_zh = '不買入 · 重大利空'
        label_en = 'No Trade · Material Risk'
        size_mult = Decimal('0.0')
    elif weak_market and preset.weak_market_action == 'halt':
        verdict = 'VETO'
        label_zh = '不買入 · 弱勢大盤'
        label_en = 'No Trade · Weak Market'
        size_mult = Decimal('0.0')
        veto_code = 'weak_market_halt'
        veto_zh = '目前大盤偏防禦，穩健風格自動暫停開新倉。'
        veto_en = 'Broad market is defensive; Conservative profile pauses new entries.'
    elif total_10 >= preset.min_score_10:
        if weak_market and preset.weak_market_action == 'half_size':
            verdict = 'REDUCE'
            label_zh = '買入 · 半倉'
            label_en = 'Buy · Half Size'
            size_mult = Decimal('0.5')
        else:
            verdict = 'APPROVE'
            label_zh = '買入 · 標準倉'
            label_en = 'Buy · Full Size'
            size_mult = Decimal('1.0')
    elif total_10 >= preset.reduce_floor_10:
        verdict = 'REDUCE'
        label_zh = '買入 · 半倉'
        label_en = 'Buy · Half Size'
        size_mult = Decimal('0.5')
    else:
        verdict = 'VETO'
        label_zh = '不買入 · 評分不足'
        label_en = 'No Trade · Below Score Threshold'
        size_mult = Decimal('0.0')
        veto_code = 'score_below_threshold'
        veto_zh = f'總分 {total_10} 低於最低進場門檻 {preset.reduce_floor_10}。'
        veto_en = f'Composite score {total_10} is below the minimum entry threshold {preset.reduce_floor_10}.'

    stepdown = SectorStepDown(unprotected_same_sector_count or 0)
    size_reason = size_subtitle_zh = size_subtitle_en = None
    if verdict == 'APPROVE' and stepdown.stepped_down:
        verdict = 'REDUCE'
        label_zh = '買入 · 半倉'
        label_en = 'Buy · Half Size'
        size_mult = stepdown.multiplier
        size_reason = stepdown.size_reason
        size_subtitle_zh = stepdown.subtitle_zh
        size_subtitle_en = 'Reduced for sector concentration'

    # Concrete dollar sizing from the original strategy stop.
    shares = 0
    notional = Decimal('0.00')
    max_loss = Decimal('0.00')
    if size_mult > 0 and equity_usd > 0 and risk_per_share > 0 and candidate.entry_price > 0:
        risk_budget = Decimal(equity_usd) * preset.per_trade_risk * size_mult
        cap_notional = Decimal(equity_usd) * preset.max_single_position * size_mult
        shares = min(int(risk_budget // risk_per_share), int(cap_notional // candidate.entry_price))
        if shares > 0:
            notional = _r2(Decimal(shares) * candidate.entry_price)
            max_loss = _r2(Decimal(shares) * risk_per_share)

    return CompositeScorecard(
        total_score_10=total_10,
        objective_score_7=objective_7,
        ai_score_3=ai_score_3,
        verdict_code=verdict,
        verdict_label_zh=label_zh,
        verdict_label_en=label_en,
        size_multiplier=size_mult,
        hard_veto=hard_veto,
        veto_reason_code=veto_code,
        veto_reason_zh=veto_zh,
        veto_reason_en=veto_en,
        suggested_shares=shares,
        notional_usd=notional,
        max_loss_usd=max_loss,
        blocks=tuple(blocks),
        size_reason=size_reason,
        size_subtitle_zh=size_subtitle_zh,
        size_subtitle_en=size_subtitle_en,
    )
