"""Whether the compositor blurs, as it says in `ext-background-effect-v1`.

`ext_background_effect_manager_v1` sends its `capabilities` when bound and
again at each change. big-compositor decides an `[effects] blur` nobody switched
from its renderer, on with a graphics card and off drawn in software, and only
this announcement tells a program what it decided.

libwayland-client is reached through ctypes: GTK links it already, and the
protocol is one global with one event.
"""

import ctypes
import os
from ctypes import CFUNCTYPE, POINTER, Structure, Union, c_char_p, c_int, c_uint32, c_void_p

MANAGER = b"ext_background_effect_manager_v1"
CAPABILITY_BLUR = 1
_GET_REGISTRY = 1
_BIND = 0
_DESTROY = 0
_MARSHAL_DESTROY = 1


class _Message(Structure):
    _fields_ = [("name", c_char_p), ("signature", c_char_p), ("types", POINTER(c_void_p))]


class _Interface(Structure):
    _fields_ = [
        ("name", c_char_p),
        ("version", c_int),
        ("method_count", c_int),
        ("methods", POINTER(_Message)),
        ("event_count", c_int),
        ("events", POINTER(_Message)),
    ]


class _Argument(Union):
    _fields_ = [("u", c_uint32), ("s", c_char_p), ("o", c_void_p)]


_GLOBAL = CFUNCTYPE(None, c_void_p, c_void_p, c_uint32, c_char_p, c_uint32)
_GLOBAL_REMOVE = CFUNCTYPE(None, c_void_p, c_void_p, c_uint32)
_CAPABILITIES = CFUNCTYPE(None, c_void_p, c_void_p, c_uint32)

_client = ctypes.CDLL("libwayland-client.so.0")
_client.wl_display_connect.argtypes = [c_char_p]
_client.wl_display_connect.restype = c_void_p
_client.wl_display_disconnect.argtypes = [c_void_p]
_client.wl_display_roundtrip.argtypes = [c_void_p]
_client.wl_display_dispatch.argtypes = [c_void_p]
_client.wl_display_get_fd.argtypes = [c_void_p]
_client.wl_proxy_get_version.argtypes = [c_void_p]
_client.wl_proxy_get_version.restype = c_uint32
_client.wl_proxy_marshal_array_flags.argtypes = [
    c_void_p,
    c_uint32,
    c_void_p,
    c_uint32,
    c_uint32,
    POINTER(_Argument),
]
_client.wl_proxy_marshal_array_flags.restype = c_void_p
_client.wl_proxy_add_listener.argtypes = [c_void_p, POINTER(c_void_p), c_void_p]
_client.wl_proxy_destroy.argtypes = [c_void_p]
_registry_interface = _Interface.in_dll(_client, "wl_registry_interface")

# Only what is sent and received: `destroy`, and the `capabilities` event.
_no_types = (c_void_p * 1)()
_manager_methods = (_Message * 1)(_Message(b"destroy", b"", _no_types))
_manager_events = (_Message * 1)(_Message(b"capabilities", b"u", _no_types))
_manager_interface = _Interface(MANAGER, 1, 1, _manager_methods, 1, _manager_events)


class BlurAnnouncement:
    """The compositor's word on its blur, followed on a connection of its own.

    `blurs` is false where the compositor offers no background effect. Read
    the connection with `dispatch` when `fileno` is readable to follow a change.
    """

    def __init__(self) -> None:
        self.blurs = False
        self._manager: int | None = None
        self._manager_name = 0
        # Kept here: libwayland calls them for as long as the proxies live.
        self._callbacks = (
            _GLOBAL(self._on_global),
            _GLOBAL_REMOVE(self._on_global_remove),
            _CAPABILITIES(self._on_capabilities),
        )
        self._registry_listener = (c_void_p * 2)(
            *(ctypes.cast(callback, c_void_p) for callback in self._callbacks[:2])
        )
        self._manager_listener = (c_void_p * 1)(ctypes.cast(self._callbacks[2], c_void_p))
        # libwayland falls back to `wayland-0` without WAYLAND_DISPLAY, which
        # outside the session is somebody else's compositor.
        socket = os.environ.get("WAYLAND_DISPLAY")
        if not socket:
            raise ConnectionError("not in a Wayland session")
        self._display = _client.wl_display_connect(os.fsencode(socket))
        if not self._display:
            raise ConnectionError(f"no Wayland compositor answered on {socket}")
        new_id = (_Argument * 1)(_Argument(o=None))
        self._registry = _client.wl_proxy_marshal_array_flags(
            self._display,
            _GET_REGISTRY,
            ctypes.addressof(_registry_interface),
            _client.wl_proxy_get_version(self._display),
            0,
            new_id,
        )
        _client.wl_proxy_add_listener(self._registry, self._registry_listener, None)
        # The first round trip brings the globals, the second the capabilities.
        for _ in range(2):
            if _client.wl_display_roundtrip(self._display) < 0:
                self.close()
                raise ConnectionError("the Wayland compositor closed the connection")

    def fileno(self) -> int:
        return int(_client.wl_display_get_fd(self._display))

    def dispatch(self) -> None:
        """Read what the compositor sent; raise ConnectionError once it is gone."""
        if _client.wl_display_dispatch(self._display) < 0:
            raise ConnectionError("the Wayland compositor closed the connection")

    def close(self) -> None:
        if self._manager is not None:
            _client.wl_proxy_marshal_array_flags(
                self._manager, _DESTROY, None, 1, _MARSHAL_DESTROY, None
            )
            self._manager = None
        _client.wl_proxy_destroy(self._registry)
        _client.wl_display_disconnect(self._display)

    def _on_global(
        self, _data: int, registry: int, name: int, interface: bytes, _version: int
    ) -> None:
        if interface != MANAGER or self._manager is not None:
            return
        bind = (_Argument * 4)(
            _Argument(u=name), _Argument(s=MANAGER), _Argument(u=1), _Argument(o=None)
        )
        self._manager = _client.wl_proxy_marshal_array_flags(
            registry, _BIND, ctypes.addressof(_manager_interface), 1, 0, bind
        )
        self._manager_name = name
        _client.wl_proxy_add_listener(self._manager, self._manager_listener, None)

    def _on_global_remove(self, _data: int, _registry: int, name: int) -> None:
        if self._manager is not None and name == self._manager_name:
            self.blurs = False

    def _on_capabilities(self, _data: int, _manager: int, flags: int) -> None:
        self.blurs = bool(flags & CAPABILITY_BLUR)


def announced_blur() -> bool:
    """Return whether the session's compositor says it blurs, asked once."""
    announcement = BlurAnnouncement()
    try:
        return announcement.blurs
    finally:
        announcement.close()
