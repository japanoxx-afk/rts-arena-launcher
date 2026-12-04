ENTRY(entry)
SECTIONS {
  . = 0;
  .all : { *(.text.entry) *(.text*) *(.rodata*) *(.data*) *(.got*) *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.debug*) }
}
