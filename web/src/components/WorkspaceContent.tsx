import AnalysisChat from './AnalysisChat';
import type { UseChatsResult } from '../lib/chats';

type Props = {
  chats: UseChatsResult;
};

export default function WorkspaceContent({ chats }: Props) {
  return <AnalysisChat chats={chats} />;
}
