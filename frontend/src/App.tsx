import { Cpu } from "lucide-react";

export function App() {
  return (
    <div className="flex h-full items-center justify-center bg-hub-bg text-slate-200">
      <div className="flex items-center gap-3 rounded-xl border border-hub-border bg-hub-panel px-5 py-4 shadow-lg">
        <Cpu className="h-5 w-5 text-hub-accent" />
        <div>
          <h1 className="text-sm font-semibold">OmniAI Hub</h1>
          <p className="text-xs text-slate-400">Milestone 0 Foundation Ready</p>
        </div>
      </div>
    </div>
  );
}

export default App;
