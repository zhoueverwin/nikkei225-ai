import { useState, useEffect, useRef } from "react";
import { API } from "../utils";
import AgentTasksIndicator from "./AgentTasksIndicator";
import { useAuth } from "../context/AuthContext";

export default function Header({
  onSelectStock,
  onHomeClick,
}: {
  onSelectStock: (code: string) => void;
  onHomeClick: () => void;
}) {
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<{ code: string; name: string }[]>([]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchIndex, setSearchIndex] = useState(-1);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const { user, openLoginModal, signOut } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (searchQuery.length < 1) { setSearchResults([]); setSearchOpen(false); return; }
    const t = setTimeout(() => {
      fetch(`${API}/api/search?q=${encodeURIComponent(searchQuery)}`)
        .then(r => r.json())
        .then(data => {
          const arr = Array.isArray(data) ? data : [];
          setSearchResults(arr);
          setSearchOpen(arr.length > 0);
        })
        .catch(() => { setSearchResults([]); setSearchOpen(false); });
    }, 200);
    return () => clearTimeout(t);
  }, [searchQuery]);

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") { e.preventDefault(); setSearchIndex(i => Math.min(i + 1, searchResults.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSearchIndex(i => Math.max(i - 1, -1)); }
    else if (e.key === "Enter" && searchIndex >= 0 && searchResults[searchIndex]) {
      e.preventDefault();
      select(searchResults[searchIndex].code);
    } else if (e.key === "Escape") { setSearchOpen(false); setSearchQuery(""); }
  }

  function select(code: string) {
    onSelectStock(code);
    setSearchQuery("");
    setSearchResults([]);
    setSearchOpen(false);
    setSearchIndex(-1);
  }

  return (
    <header className="sticky top-0 z-50 bg-[#1A1A2E] px-4 h-11 flex items-center gap-3">
      <button onClick={onHomeClick} className="flex items-center gap-1.5 hover:opacity-80" aria-label="ホームに戻る">
        <span className="brand-mark text-white font-bold text-sm tracking-wider">N225</span>
        <span className="text-white/30 text-[10px] font-medium">AI</span>
      </button>

      <div className="flex-1 max-w-sm mx-auto relative">
        <input
          ref={searchInputRef}
          type="search"
          role="combobox"
          aria-expanded={searchOpen}
          aria-controls="search-results"
          aria-activedescendant={searchIndex >= 0 ? `search-${searchIndex}` : undefined}
          aria-label="銘柄コード・企業名で検索"
          placeholder="銘柄コード or 企業名"
          value={searchQuery}
          onChange={e => { setSearchQuery(e.target.value); setSearchIndex(-1); }}
          onKeyDown={handleKeyDown}
          onFocus={() => searchResults.length > 0 && setSearchOpen(true)}
          className="w-full px-3 py-1 text-xs bg-white/10 border border-white/20 rounded text-white placeholder:text-white/40 focus:outline-none focus:bg-white/15 focus:border-white/40"
        />
        {searchOpen && searchResults.length > 0 && (
          <div id="search-results" role="listbox" className="absolute top-full left-0 right-0 mt-1 bg-white border border-border shadow-lg overflow-hidden z-50">
            {searchResults.map((s, i) => (
              <button
                key={s.code}
                id={`search-${i}`}
                role="option"
                aria-selected={i === searchIndex}
                onMouseDown={e => { e.preventDefault(); select(s.code); }}
                className={`w-full text-left px-3 py-2 text-xs flex items-center gap-2 text-text-primary ${i === searchIndex ? "bg-surface-hover" : "hover:bg-surface-hover"}`}
              >
                <span className="font-mono text-text-muted text-[10px]">{s.code}</span>
                <span>{s.name}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      <AgentTasksIndicator />

      {user ? (
        <div className="relative">
          <button
            onClick={() => setMenuOpen((v) => !v)}
            onBlur={() => setTimeout(() => setMenuOpen(false), 150)}
            className="flex items-center gap-1.5 px-2 py-1 text-[11px] text-white/80 hover:text-white hover:bg-white/10 rounded"
            aria-label="アカウントメニュー"
          >
            <span className="w-5 h-5 rounded-full bg-white/20 flex items-center justify-center text-[10px] font-medium">
              {(user.name || user.email).slice(0, 1).toUpperCase()}
            </span>
            <span className="hidden sm:inline max-w-[120px] truncate">{user.name || user.email.split("@")[0]}</span>
            {user.tier === "pro" && <span className="text-[9px] px-1 py-0.5 bg-accent/30 text-white rounded">PRO</span>}
            {user.tier === "trial" && <span className="text-[9px] px-1 py-0.5 bg-white/20 rounded">TRIAL</span>}
          </button>
          {menuOpen && (
            <div className="absolute right-0 top-full mt-1 w-44 bg-white border border-border shadow-lg rounded-sm overflow-hidden z-50">
              <div className="px-3 py-2 border-b border-border">
                <div className="text-[10px] text-text-muted">ログイン中</div>
                <div className="text-xs truncate text-text-primary">{user.email}</div>
              </div>
              <button
                onMouseDown={(e) => { e.preventDefault(); window.history.pushState(null, "", "/account"); window.dispatchEvent(new PopStateEvent("popstate")); setMenuOpen(false); }}
                className="w-full text-left px-3 py-2 text-xs text-text-primary hover:bg-surface-hover"
              >マイページ</button>
              <button
                onMouseDown={(e) => { e.preventDefault(); signOut(); setMenuOpen(false); }}
                className="w-full text-left px-3 py-2 text-xs text-text-primary hover:bg-surface-hover border-t border-border"
              >ログアウト</button>
            </div>
          )}
        </div>
      ) : (
        <button
          onClick={() => openLoginModal("login")}
          className="px-3 py-1 text-[11px] text-white/90 hover:text-white bg-white/10 hover:bg-white/20 rounded"
        >
          ログイン
        </button>
      )}
    </header>
  );
}
