export function FIEADisclaimer({ compact = false }: { compact?: boolean }) {
  if (compact) {
    return (
      <p className="text-[10px] text-text-muted leading-relaxed">
        ※ 本コンテンツは情報提供を目的としたものであり、特定銘柄の売買を推奨するものではありません。投資判断はご自身の責任で行ってください。
      </p>
    );
  }
  return (
    <div className="border-t border-border mt-8 pt-4">
      <p className="text-[11px] text-text-muted leading-relaxed">
        <strong className="text-text-secondary">【金融商品取引法に基づく表示】</strong>
        {" "}
        本コンテンツは情報提供を目的としたものであり、特定銘柄の売買を推奨するものではありません。
        提供する情報は作成時点での一般的な分析であり、将来の運用成果を保証するものではありません。
        投資判断はご自身の責任において行ってください。
        本サービスは金融商品取引法上の「投資助言業」登録を受けていません。
      </p>
    </div>
  );
}
