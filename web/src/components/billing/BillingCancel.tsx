export function BillingCancel({ onHome }: { onHome: () => void }) {
  return (
    <div className="max-w-md mx-auto px-4 py-16 text-center">
      <div className="text-4xl mb-4">←</div>
      <h1 className="text-xl font-serif mb-2">決済をキャンセルしました</h1>
      <p className="text-sm text-text-muted mb-6">
        ご不明な点がございましたら、いつでもマイページからプランに加入いただけます。
      </p>
      <button
        onClick={onHome}
        className="px-5 py-2.5 bg-accent text-white text-sm rounded-sm hover:bg-accent/90"
      >
        ホームへ戻る
      </button>
    </div>
  );
}
