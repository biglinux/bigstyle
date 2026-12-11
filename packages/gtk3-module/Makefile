PREFIX ?= /usr
LIBDIR ?= $(PREFIX)/lib
DESTDIR ?=

PROTOCOL_DIR := $(shell pkg-config --variable=pkgdatadir wayland-protocols)
PROTOCOL_XML := $(PROTOCOL_DIR)/staging/ext-background-effect/ext-background-effect-v1.xml
SCANNER := $(shell pkg-config --variable=wayland_scanner wayland-scanner)

BUILD := build
MODULE := $(BUILD)/libbigstyle-gtk3.so
GENERATED := $(BUILD)/ext-background-effect-v1-client-protocol.h \
             $(BUILD)/ext-background-effect-v1-protocol.c

CFLAGS ?= -O2 -g
override CFLAGS += -std=c11 -Wall -Wextra -Wno-unused-parameter -fPIC -fvisibility=hidden
override CFLAGS += $(shell pkg-config --cflags gtk+-3.0 gtk+-wayland-3.0 wayland-client)
override CFLAGS += -I$(BUILD)
LDLIBS := $(shell pkg-config --libs gtk+-3.0 wayland-client)

all: $(MODULE)

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/ext-background-effect-v1-client-protocol.h: $(PROTOCOL_XML) | $(BUILD)
	$(SCANNER) client-header $(PROTOCOL_XML) $@

$(BUILD)/ext-background-effect-v1-protocol.c: $(PROTOCOL_XML) | $(BUILD)
	$(SCANNER) private-code $(PROTOCOL_XML) $@

$(MODULE): src/bigstyle-gtk3.c src/background-effect.c src/background-effect.h \
           src/window-frame.c src/window-frame.h src/follow-file.c src/follow-file.h $(GENERATED)
	$(CC) $(CFLAGS) -shared -o $@ src/bigstyle-gtk3.c src/background-effect.c \
	    src/window-frame.c src/follow-file.c $(BUILD)/ext-background-effect-v1-protocol.c \
	    $(LDFLAGS) $(LDLIBS)

install: $(MODULE)
	install -Dm755 $(MODULE) $(DESTDIR)$(LIBDIR)/gtk-3.0/modules/libbigstyle-gtk3.so

clean:
	rm -rf $(BUILD)

.PHONY: all install clean
