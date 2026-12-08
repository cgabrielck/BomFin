"""Durable local paper acknowledgement adapter. No network and no simulated fills."""
from uuid import uuid4

from gabfin.contracts.order import OrderCommand, OrderEvent
from gabfin.oms.store import OutboxStore, OMSRejected


class PaperBroker:
    def __init__(self,path,*,clock,environment='paper'):
        if environment != 'paper':
            raise ValueError('Only local paper environment is supported')
        self.store = OutboxStore(path)
        self.clock = clock
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS paper_orders (id TEXT PRIMARY KEY, command TEXT NOT NULL, event TEXT NOT NULL)')

    def submit(self,command):
        command = OrderCommand.model_validate_json(command.model_dump_json())
        now = self.clock()
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM paper_orders WHERE id=?',(str(command.client_order_id),)).fetchone()
            if row:
                if row['command'] != command.model_dump_json():
                    raise OMSRejected('paper_command_conflict')
                return OrderEvent.model_validate_json(row['event'])
            event = OrderEvent(schema_version='1.0',event_id=uuid4(),broker_id='paper:'+str(command.client_order_id),
                client_order_id=command.client_order_id,status='acknowledged',cum_fill_qty='0',fill_price=None,
                fill_evidence='unavailable',evidence_id=None,event_at=now,received_at=now,available_at=now,
                dedup_key='paper-ack:'+str(command.client_order_id))
            db.execute('INSERT INTO paper_orders VALUES(?,?,?)',
                (str(command.client_order_id),command.model_dump_json(),event.model_dump_json()))
            return event

    def cancel(self,command):
        command = OrderCommand.model_validate_json(command.model_dump_json())
        with self.store.transaction() as db:
            row = db.execute('SELECT * FROM paper_orders WHERE id=?',(str(command.client_order_id),)).fetchone()
            if row is None:
                return None
            if row['command'] != command.model_dump_json():
                raise OMSRejected('paper_command_conflict')
            previous = OrderEvent.model_validate_json(row['event'])
            if previous.status in ('filled','canceled','rejected'):
                return previous
            now = self.clock()
            event = OrderEvent(schema_version='1.0',event_id=uuid4(),broker_id=previous.broker_id,
                client_order_id=command.client_order_id,status='canceled',cum_fill_qty=previous.cum_fill_qty,
                fill_price=previous.fill_price,fill_evidence=previous.fill_evidence,evidence_id=previous.evidence_id,
                event_at=now,received_at=now,available_at=now,dedup_key='paper-cancel:'+str(command.client_order_id))
            db.execute('UPDATE paper_orders SET event=? WHERE id=?',(event.model_dump_json(),str(command.client_order_id)))
            return event

    def lookup(self,client_order_id):
        with self.store.transaction() as db:
            row = db.execute('SELECT event FROM paper_orders WHERE id=?',(str(client_order_id),)).fetchone()
            return OrderEvent.model_validate_json(row['event']) if row else None

    def order_count(self):
        with self.store.transaction() as db:
            return db.execute('SELECT COUNT(*) FROM paper_orders').fetchone()[0]
