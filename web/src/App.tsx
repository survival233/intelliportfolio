import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import WorkspaceContent from './components/WorkspaceContent';
import { useChats } from './lib/chats';

export default function App() {
  const chats = useChats();

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-surface">
      <Sidebar chats={chats} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          title={chats.activeSession?.title}
          ticker={chats.activeSession?.ticker}
          onNewAnalysis={() => chats.startNewSession()}
        />
        <main className="flex-1 overflow-y-auto bg-surface">
          <WorkspaceContent chats={chats} />
        </main>
      </div>
    </div>
  );
}
