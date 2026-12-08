"""Independent notification worker. Explicit invocation sends queued alerts."""
import argparse
from datetime import datetime,timezone
import os
from pathlib import Path
import time
from gabfin.ops.notifications import Notifier,TelegramTransport


def main():
    parser=argparse.ArgumentParser(description='Drain GabFin paper alerts to configured Telegram recipient')
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    transport=TelegramTransport(token=os.environ.get('TELEGRAM_BOT_TOKEN',''),chat_id=os.environ.get('TELEGRAM_CHAT_ID',''))
    notifier=Notifier(args.database,send=transport,clock=lambda:datetime.now(timezone.utc))
    while True:
        notifier.drain()
        if args.once:return
        time.sleep(1)


if __name__=='__main__':main()
