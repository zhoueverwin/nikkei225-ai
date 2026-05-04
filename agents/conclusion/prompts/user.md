会社: {company_ticker}
決算期: {fiscal_period}

【Business Analyzer 6セクション分析】

{business_analysis}

【Business Analyzer が重み付け済みのポジティブ要因】
（各要因は `factor / weight / evidence` の形式。weight は既に確定済みであり再評価しない）

{positive_factors}

【Business Analyzer が重み付け済みのネガティブ要因】
（`[CRITICAL]` タグが evidence に含まれる要因は致命的ネガティブとして扱う）

{negative_factors}

上記の重み付き要因から net_score を計算し、5段階レーティング（POSITIVE / SLIGHTLY_POSITIVE / MIXED / SLIGHTLY_NEGATIVE / NEGATIVE）を決定してください。JSON 形式のみで出力してください。
