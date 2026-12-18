"""Panasonic ID, its token endpoint and Comfort Cloud, faked together on one
test server, for the session and the command line."""

import json
from dataclasses import dataclass, field

from aiohttp import web
from aiohttp.test_utils import TestServer
from fake_panasonic_id import FakePanasonicId

DEVICE_GROUPS = {
    "groupList": [
        {
            "groupId": 1,
            "deviceList": [
                {"deviceGuid": "B000000001", "deviceType": "2", "deviceName": "Main"},
                {"deviceGuid": "air-con", "deviceType": "1", "deviceName": "Bedroom"},
            ],
        },
        {
            "groupId": 2,
            "deviceIdList": [{"deviceGuid": "B000000002", "deviceType": "2"}],
        },
    ]
}


@dataclass
class FakeCloud(FakePanasonicId):
    issued: int = 0  # access tokens handed out so far
    refusing_refresh: bool = False
    expired_answers: int = 0  # how many cloud requests to answer with 4100
    client_id_answer: tuple[int, dict] = (200, {"clientId": "client-1"})
    cloud_seen: list[tuple[str, dict]] = field(default_factory=list)
    # The transfer route's answers, by apiName: (status, answer)
    transfers: dict[str, tuple[int, object]] = field(default_factory=dict)
    transfer_seen: list[dict] = field(default_factory=list)
    token_seen: list[dict] = field(default_factory=list)

    def app(self) -> web.Application:
        app = super().app()
        app.router.add_post("/oauth/token", self.token)
        app.router.add_post("/auth/v2/login", self.client_id)
        app.router.add_get("/device/group", self.groups)
        app.router.add_post("/remote/v1/app/common/transfer", self.transfer)
        return app

    def paths(self) -> list[str]:
        return [path for _, path, _ in self.seen]

    async def token(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.token_seen.append(body)
        if body["grant_type"] == "refresh_token" and self.refusing_refresh:
            return web.json_response({"error": "invalid_grant"}, status=403)
        self.issued += 1
        return web.json_response(
            {
                "access_token": f"access-{self.issued}",
                "refresh_token": f"refresh-{self.issued}",
                "scope": "openid",
                "expires_in": 86400,
            }
        )

    async def client_id(self, request: web.Request) -> web.Response:
        self.cloud_seen.append(("/auth/v2/login", dict(request.headers)))
        status, answer = self.client_id_answer
        return web.json_response(answer, status=status)

    async def groups(self, request: web.Request) -> web.Response:
        self.cloud_seen.append(("/device/group", dict(request.headers)))
        if self.expired_answers:
            self.expired_answers -= 1
            return web.Response(
                status=401, text=json.dumps({"code": 4100, "message": "Token expires"})
            )
        return web.json_response(DEVICE_GROUPS)

    async def transfer(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.transfer_seen.append(body)
        status, answer = self.transfers.get(
            body.get("apiName"), (404, {"message": "?"})
        )
        return web.Response(status=status, text=json.dumps(answer))


async def start(fake: FakeCloud) -> tuple[TestServer, str]:
    server = TestServer(fake.app())
    await server.start_server()
    return server, str(server.make_url("/"))
