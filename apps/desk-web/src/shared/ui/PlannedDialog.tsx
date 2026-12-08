import { useEffect, useRef } from 'react';

export function PlannedDialog({
  name,
  onClose,
}: {
  name: string | null;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (name) {
      if (!ref.current?.open) ref.current?.showModal();
    } else if (ref.current?.open) {
      ref.current.close();
    }
  }, [name]);

  return (
    <dialog
      ref={ref}
      className="planned-dialog"
      onClose={onClose}
      aria-labelledby="planned-title"
    >
      <h2 id="planned-title">{name} · 尚未接入</h2>
      <p>
        這個入口僅標示規劃中的功能位置，目前不會啟動研究、讀取券商帳戶或執行交易。
      </p>
      <form method="dialog" className="dialog-actions">
        <button type="submit" className="btn btn-primary">
          明白，返回工作台
        </button>
      </form>
    </dialog>
  );
}
