"""GabFin operational commands. Inspection never activates trading."""
import argparse
import json
from pathlib import Path
from gabfin.ops.health import doctor


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    inspect=commands.add_parser('doctor',help='Read local component health without changing state')
    inspect.add_argument('--runtime',type=Path,default=Path('runtime'))
    backup=commands.add_parser('backup',help='Consistent SQLite snapshot to a new file')
    backup.add_argument('--database',type=Path,required=True)
    backup.add_argument('--output',type=Path,required=True)
    restore=commands.add_parser('restore',help='Restore a SQLite ledger to a new file; never overwrites')
    restore.add_argument('--source',type=Path,required=True)
    restore.add_argument('--destination',type=Path,required=True)
    serve=commands.add_parser('serve',help='Serve the TLS paper desk; executor requires independent trusted composition')
    serve.add_argument('--mode',choices=['paper'],required=True)
    serve.add_argument('--runtime',type=Path,default=Path('runtime'))
    serve.add_argument('--cert');serve.add_argument('--key');serve.add_argument('--origin')
    serve.add_argument('--host',default='127.0.0.1');serve.add_argument('--port',type=int,default=19443)
    serve.add_argument('--offline',action='store_true')
    serve.add_argument('--env-file',type=Path,help='Explicit local settings file; defaults to the repository .env when present')
    serve.add_argument('--account-id',help='Expected paper account for the independent read-only publisher')
    serve.add_argument('--executor-factory',help='Trusted local module:function returning (approved runtime, flush); operator code only')
    serve.add_argument('--instrument',type=Path);serve.add_argument('--tape',type=Path)
    serve.add_argument('--market-instrument',type=Path,action='append',default=[])
    serve.add_argument('--learning-account')
    serve.add_argument('--learning-oms',type=Path)
    serve.add_argument('--dist',default=str(Path(__file__).resolve().parents[2]/'apps/desk-web/dist'))
    serve.add_argument('--session-seconds',type=int,default=3600)
    serve.add_argument('--pairing-seconds',type=int,default=900)
    setup=commands.add_parser('setup-account',help='Verify and persist a read-only paper account binding')
    setup.add_argument('--runtime',type=Path,default=Path('runtime'))
    setup.add_argument('--env-file',type=Path)
    args=parser.parse_args(argv)
    if args.command=='setup-account':
        from gabfin.ops.bootstrap import setup_account
        return setup_account(args)
    if args.command=='serve':
        if bool(args.learning_account)!=bool(args.learning_oms):
            parser.error('--learning-account and --learning-oms must be supplied together')
        args.bootstrap=True
        from gabfin.ops.launcher import serve as launch
        return launch(args)
    if args.command=='backup':
        import sqlite3
        from contextlib import closing
        created=False
        try:
            if not args.database.is_file() or args.database.is_symlink():raise ValueError()
            # Exclusive creation refuses existing destinations, including symlinks.
            with args.output.open('xb'):pass
            created=True
            with closing(sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as source:
                with closing(sqlite3.connect(args.output,timeout=1)) as destination:
                    import time
                    deadline=time.monotonic()+10
                    def progress(*_):
                        if time.monotonic()>deadline:raise ValueError('backup_timeout')
                    source.backup(destination,pages=256,progress=progress,sleep=.01)
                    if destination.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError()
            print(json.dumps(dict(status='completed',kind='sqlite_snapshot')))
            return 0
        except (OSError,ValueError,sqlite3.Error):
            if created:args.output.unlink(missing_ok=True)
            print(json.dumps(dict(status='rejected',reason='backup_unavailable')))
            return 2
    if args.command=='restore':
        from gabfin.ops.restore import restore_database, RestoreRejected
        try:
            report=restore_database(source=args.source,destination=args.destination)
        except RestoreRejected as rejection:
            print(json.dumps(dict(status='rejected',reason=rejection.code)))
            return 2
        print(json.dumps(report,allow_nan=False))
        return 0
    report=doctor(args.runtime)
    print(json.dumps(report,allow_nan=False))
    return 0 if report['state']=='healthy' else 2


if __name__=='__main__':
    raise SystemExit(main())
