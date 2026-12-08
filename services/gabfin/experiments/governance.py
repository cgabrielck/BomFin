"""Immutable proposal registry. Activation selects data, never executes uploaded code."""
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
import json
import sqlite3
from threading import RLock
from uuid import UUID, uuid4

from gabfin.contracts.support import HarnessProposal
from gabfin.storage.database import open_database


class GovernanceRejected(ValueError):
    pass


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


class Governance:
    def __init__(self,path,*,owner_id,clock):
        self.path,self.owner_id,self.clock=path,UUID(str(owner_id)),clock
        self.lock=RLock()
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS gov_identity (owner TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS gov_state (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT NOT NULL, policy TEXT);
                INSERT OR IGNORE INTO gov_state VALUES(1,'initial',NULL);
                CREATE TABLE IF NOT EXISTS gov_proposals (id TEXT PRIMARY KEY,payload TEXT NOT NULL,artifact BLOB NOT NULL,digest TEXT NOT NULL UNIQUE);
                CREATE TABLE IF NOT EXISTS gov_approvals (id TEXT PRIMARY KEY,proposal TEXT NOT NULL,digest TEXT NOT NULL,owner TEXT NOT NULL,expires TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS gov_approval_epochs (approval TEXT PRIMARY KEY,epoch INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS gov_epoch (id INTEGER PRIMARY KEY CHECK(id=1),epoch INTEGER NOT NULL);
                INSERT OR IGNORE INTO gov_epoch VALUES(1,0);
                CREATE TABLE IF NOT EXISTS gov_deployments (seq INTEGER PRIMARY KEY,version TEXT NOT NULL,proposal TEXT,owner TEXT NOT NULL,at TEXT NOT NULL,action TEXT NOT NULL);
                CREATE TRIGGER IF NOT EXISTS gov_proposal_no_update BEFORE UPDATE ON gov_proposals BEGIN SELECT RAISE(ABORT,'immutable proposal'); END;
                CREATE TRIGGER IF NOT EXISTS gov_proposal_no_delete BEFORE DELETE ON gov_proposals BEGIN SELECT RAISE(ABORT,'immutable proposal'); END;
                CREATE TRIGGER IF NOT EXISTS gov_approval_no_update BEFORE UPDATE ON gov_approvals BEGIN SELECT RAISE(ABORT,'immutable approval'); END;
                CREATE TRIGGER IF NOT EXISTS gov_approval_no_delete BEFORE DELETE ON gov_approvals BEGIN SELECT RAISE(ABORT,'immutable approval'); END;
                CREATE TRIGGER IF NOT EXISTS gov_deploy_no_update BEFORE UPDATE ON gov_deployments BEGIN SELECT RAISE(ABORT,'immutable deployment'); END;
                CREATE TRIGGER IF NOT EXISTS gov_deploy_no_delete BEFORE DELETE ON gov_deployments BEGIN SELECT RAISE(ABORT,'immutable deployment'); END;
            ''')
            owners=db.execute('SELECT owner FROM gov_identity').fetchall()
            if owners and owners[0][0]!=str(self.owner_id):
                raise PermissionError('Owner mismatch')
            if not owners:db.execute('INSERT INTO gov_identity VALUES(?)',(str(self.owner_id),))

    @contextmanager
    def db(self):
        db=open_database(self.path);db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:
            db.rollback();raise
        finally:db.close()

    def _now(self):
        from datetime import timezone
        value=self.clock()
        if value.tzinfo is None or value.utcoffset() is None:raise ValueError('Aware clock required')
        return value.astimezone(timezone.utc)

    def _owner(self,owner):
        if UUID(str(owner))!=self.owner_id:raise PermissionError('Owner required')

    def current(self):
        with self.db() as db:return db.execute('SELECT version FROM gov_state WHERE id=1').fetchone()[0]

    def strategy_approved(self,strategy,policy):
        with self.db() as db:
            state=db.execute('SELECT * FROM gov_state WHERE id=1').fetchone()
            return state['version']!='initial' and state['version']==strategy and state['policy']==policy

    def _selection(self,db,version):
        row=db.execute('''SELECT p.payload,p.artifact FROM gov_deployments d JOIN gov_proposals p ON p.id=d.proposal
            WHERE d.version=? AND d.action='activate' ORDER BY d.seq DESC LIMIT 1''',(version,)).fetchone()
        if row is None:
            return dict(policy_version=None,artifact=None,kind=None)
        payload=json.loads(row['payload'])
        if sha256(row['artifact']).hexdigest()!=payload['proposal']['artifact_hash']:
            raise GovernanceRejected('artifact_changed')
        return dict(policy_version=payload['policy_version'],artifact=row['artifact'],kind=payload['kind'])

    def restore(self,runtime):
        with self.lock, getattr(runtime,'transition_lock',RLock()):
            runtime.pause_entries=True
            with self.db() as db:
                state=db.execute('SELECT * FROM gov_state WHERE id=1').fetchone()
                selection=self._selection(db,state['version'])
            runtime.select_version(state['version'],**selection)
            # Recovery remains paused until explicit resume after reconciliation.
            return state['version']

    def propose(self,proposal,artifact,*,kind,failures,policy_version):
        proposal=HarnessProposal.model_validate_json(proposal.model_dump_json())
        if (kind not in ('code','config') or not isinstance(artifact,bytes) or len(artifact)>1024*1024
                or sha256(artifact).hexdigest()!=proposal.artifact_hash or proposal.approval is not None
                or not policy_version or not failures or any(not isinstance(v,str) or not v.strip() for v in failures)):
            raise GovernanceRejected('invalid_proposal')
        payload=canonical(dict(proposal=proposal.model_dump(mode='json'),kind=kind,
            failures=list(failures),policy_version=policy_version))
        digest=sha256(payload.encode()).hexdigest()
        with self.db() as db:
            row=db.execute('SELECT payload,artifact FROM gov_proposals WHERE id=?',(str(proposal.proposal_id),)).fetchone()
            if row:
                if row['payload']!=payload or row['artifact']!=artifact:raise GovernanceRejected('proposal_conflict')
                return proposal.proposal_id
            db.execute('INSERT INTO gov_proposals VALUES(?,?,?,?)',(str(proposal.proposal_id),payload,artifact,digest))
        return proposal.proposal_id

    def get(self,key):
        with self.db() as db:
            row=db.execute('SELECT payload,digest FROM gov_proposals WHERE id=?',(str(key),)).fetchone()
            if row is None:raise KeyError(key)
            return json.loads(row['payload'])|{'approval_digest':row['digest']}

    def approve(self,key,digest,owner,*,ttl):
        self._owner(owner)
        if not timedelta(0)<ttl<=timedelta(days=1):raise GovernanceRejected('approval_ttl')
        with self.db() as db:
            row=db.execute('SELECT * FROM gov_proposals WHERE id=?',(str(key),)).fetchone()
            if row is None or row['digest']!=digest:raise GovernanceRejected('approval_hash_mismatch')
            payload=json.loads(row['payload']);state=db.execute('SELECT * FROM gov_state WHERE id=1').fetchone()
            if payload['proposal']['base_version']!=state['version']:raise GovernanceRejected('baseline_changed')
            if state['policy'] is not None and state['policy']!=payload['policy_version']:raise GovernanceRejected('policy_baseline_changed')
            # Initial policy identity is pinned on first explicit owner approval.
            db.execute('UPDATE gov_state SET policy=COALESCE(policy,?) WHERE id=1',(payload['policy_version'],))
            approval=uuid4()
            db.execute('INSERT INTO gov_approvals VALUES(?,?,?,?,?)',
                (str(approval),str(key),digest,str(owner),(self._now()+ttl).isoformat()))
            db.execute('INSERT INTO gov_approval_epochs SELECT ?,epoch FROM gov_epoch WHERE id=1',(str(approval),))
            return approval

    def set_policy_baseline(self,version,owner):
        self._owner(owner)
        if not isinstance(version,str) or not version.strip():raise ValueError('Policy version required')
        with self.db() as db:
            db.execute('UPDATE gov_state SET policy=? WHERE id=1',(version,))
            db.execute('UPDATE gov_epoch SET epoch=epoch+1 WHERE id=1')

    def activate(self,key,*,runtime):
        # Do not restore entries after any failure, including a failed switch.
        with self.lock, getattr(runtime,'transition_lock',RLock()):
            was_paused=runtime.pause_entries;runtime.pause_entries=True
            if runtime.reconcile() is not True:raise GovernanceRejected('reconciliation_required')
            with self.db() as db:
                row=db.execute('SELECT * FROM gov_proposals WHERE id=?',(str(key),)).fetchone()
                if row is None:raise GovernanceRejected('proposal_missing')
                payload=json.loads(row['payload']);p=payload['proposal']
                if sha256(row['artifact']).hexdigest()!=p['artifact_hash'] or sha256(row['payload'].encode()).hexdigest()!=row['digest']:
                    raise GovernanceRejected('artifact_changed')
                state=db.execute('SELECT * FROM gov_state WHERE id=1').fetchone()
                if state['version']!=p['base_version'] or state['policy']!=payload['policy_version']:
                    raise GovernanceRejected('baseline_changed')
                approval=db.execute('''SELECT a.* FROM gov_approvals a JOIN gov_approval_epochs e ON e.approval=a.id
                    WHERE a.proposal=? AND a.digest=? AND a.expires>?
                    AND e.epoch=(SELECT epoch FROM gov_epoch WHERE id=1)''',
                    (str(key),row['digest'],self._now().isoformat())).fetchone()
                if approval is None:raise GovernanceRejected('approval_missing_or_expired')
                if db.execute('SELECT 1 FROM gov_deployments WHERE version=?',(p['deploy_version'],)).fetchone():
                    raise GovernanceRejected('deployment_version_reused')
                if p['rollback_version']!='initial' and not db.execute('SELECT 1 FROM gov_deployments WHERE version=?',(p['rollback_version'],)).fetchone():
                    raise GovernanceRejected('rollback_version_missing')
                db.execute('UPDATE gov_state SET version=? WHERE id=1',(p['deploy_version'],))
                db.execute('UPDATE gov_epoch SET epoch=epoch+1 WHERE id=1')
                db.execute('INSERT INTO gov_deployments(version,proposal,owner,at,action) VALUES(?,?,?,?,?)',
                    (p['deploy_version'],str(key),str(self.owner_id),self._now().isoformat(),'activate'))
            if hasattr(runtime,'select_version'):
                runtime.select_version(p['deploy_version'],policy_version=payload['policy_version'],
                    artifact=row['artifact'],kind=payload['kind'])
            runtime.pause_entries=was_paused
            return p['deploy_version']

    def rollback(self,version,owner,*,runtime):
        self._owner(owner)
        with self.lock, getattr(runtime,'transition_lock',RLock()):
            was_paused=runtime.pause_entries;runtime.pause_entries=True
            if runtime.reconcile() is not True:raise GovernanceRejected('reconciliation_required')
            with self.db() as db:
                if version!='initial' and not db.execute('SELECT 1 FROM gov_deployments WHERE version=?',(version,)).fetchone():
                    raise GovernanceRejected('rollback_version_missing')
                selection=self._selection(db,version)
                if version=='initial':
                    # Initial means no deployed strategy, not an unpinned policy.
                    selection['policy_version']=db.execute('SELECT policy FROM gov_state WHERE id=1').fetchone()[0]
                db.execute('UPDATE gov_state SET version=?,policy=? WHERE id=1',(version,selection['policy_version']))
                db.execute('UPDATE gov_epoch SET epoch=epoch+1 WHERE id=1')
                db.execute('INSERT INTO gov_deployments(version,proposal,owner,at,action) VALUES(?,NULL,?,?,?)',
                    (version,str(owner),self._now().isoformat(),'rollback'))
            if hasattr(runtime,'select_version'):
                runtime.select_version(version,**selection)
            runtime.pause_entries=was_paused
            return version
