from gabfin.providers.massive.reference import MassiveReference


def test_reference_cache_copies_and_expires_without_caching_provider_failure():
    clock=[100.0]
    class Client:
        calls=0
        def get(self,path):
            self.calls+=1
            return {'results':{'ticker':'SPY'}}
    client=Client()
    source=MassiveReference(client,clock=lambda:clock[0],ttl_seconds=5)
    source.lookup('SPY')['ticker']='bad'
    assert source.lookup('SPY')['ticker']=='SPY'
    assert client.calls==1
    clock[0]+=6
    source.lookup('SPY')
    assert client.calls==2
