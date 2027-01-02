import secrets
import time
from dataclasses import replace

import jwt
from pydantic import BaseModel, ConfigDict, ValidationError

ISSUER = "billing-session1"
AUDIENCE = "billing-gateway"
SIGNING_KEY = secrets.token_bytes(32)

class GrantDenied(Exception):
    pass

class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    iss: str
    aud: str
    sub: str
    tenant: str
    agent: str
    workload: str
    scopes: list[str]
    iat: int
    exp: int

def mint(caller, scopes,*,ttl=60, audience=AUDIENCE):
    now = int(time.time())
    return jwt.encode({
        "iss": ISSUER,
        "aud": audience,
        "sub": caller.user,
        "tenant": caller.tenant,
        "agent": caller.agent, 
        "workload": caller.workload,
        "scopes": sorted(scopes),
        "iat": now,  
        "exp": now + ttl,
    }, SIGNING_KEY, algorithm="HS256")

def delegate(caller, token):
    try:
        claims = jwt.decode(token, SIGNING_KEY, algorithms=["HS256"],
        issuer=ISSUER, audience=AUDIENCE, options={"require": list(Grant.model_fields)})
        
        grant = Grant.model_validate(claims)
    
    except jwt.ExpiredSignatureError as exec:
        raise GrantDenied("grant expired") from exec
    
    except (jwt.InvalidTokenError, ValidationError) as exc:
        raise GrantDenied("invalid grant") from exc
    
    expected = (caller.user, caller.tenant, caller.agent, caller.workload)
    actual = (grant.sub, grant.tenant, grant.agent, grant.workload)
    if expected != actual: # is caller same as the one who issued the grant?
        raise GrantDenied("grant mismatch")
    
    if not 0 < grant.exp - grant.iat <=60: # is the grant valid between 0 to 60 seconds?
        raise GrantDenied("grant lifetime invalid")
    
    return replace(caller, scopes=caller.scopes & frozenset(grant.scopes))