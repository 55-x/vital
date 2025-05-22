"""Basic connection example.
"""

import redis

r = redis.Redis(
    host='redis-11083.c325.us-east-1-4.ec2.redns.redis-cloud.com',
    port=11083,
    decode_responses=True,
    username="default",
    password="ypNRx31YzEwwbfPSmTXpkNlbng42f8vg",
)

success = r.set('foo', 'bar')
# True

result = r.get('foo')
print(result)