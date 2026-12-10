import { useEffect, useRef } from 'react';
import { useI18n } from '../i18n/I18nContext';

export function PlannedDialog({
  name,
  onClose,
}: {
  name: string | null;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const { msg } = useI18n();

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
      <h2 id="planned-title">
        {name} · {msg('尚未接入', 'Not Connected Yet')}
      </h2>
      <p>
        {msg(
          '這個入口僅標示規劃中的功能位置，目前不會啟動研究、讀取券商帳戶或執行交易。',
          'This entry marks a planned workspace capability. It does not start research, access broker accounts, or execute trades.',
        )}
      </p>
      <form method="dialog" className="dialog-actions">
        <button type="submit" className="btn btn-primary">
          {msg('明白，返回工作台', 'Got it, return to desk')}
        </button>
      </form>
    </dialog>
  );
}
