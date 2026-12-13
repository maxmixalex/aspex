#ifndef ASPEX_PRIVATE_MIGRATION_IMPORTS_H
#define ASPEX_PRIVATE_MIGRATION_IMPORTS_H
#if defined(ASPEX_MIGRATION_MODULE)
#include "ax_migration_host.h"
/* Compile-time private imports for the unchanged migration algorithms.
 * Include after ordinary declarations. The Shell entry validates and binds
 * this immutable table before either algorithm can execute. */
#define ax_services (*ax_migration_imports->services)
#define ax_storage_services (*ax_migration_imports->storage)
#define ax_resource_scope ax_migration_imports->scope
#define ax_exchange_scope_volume ax_migration_imports->volume
#define ax_exchange_get_status ax_migration_imports->status
#define ax_exchange_prepare_primary ax_migration_imports->prepare
#define ax_services_volume_creation_check ax_migration_imports->creation_check
#define ax_exchange_file_open ax_migration_imports->open
#define ax_exchange_file_read ax_migration_imports->read
#define ax_exchange_file_write ax_migration_imports->write
#define ax_exchange_file_size ax_migration_imports->size_of
#define ax_exchange_file_close ax_migration_imports->close
#define ax_exchange_stat ax_migration_imports->stat
#define ax_exchange_mkdir ax_migration_imports->mkdir
#define ax_exchange_rename ax_migration_imports->rename
#define ax_exchange_unlink ax_migration_imports->unlink
#define ax_stock_file_find_first ax_migration_imports->find_first
#define ax_stock_file_find_next ax_migration_imports->find_next
#define ax_stock_file_long_name ax_migration_imports->long_name
#define axl_enumerate ax_migration_imports->enumerate
#define ff_wtoupper ax_migration_imports->upper
#endif
#endif
