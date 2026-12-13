#ifndef ASPEX_PRIVATE_MAINTENANCE_IMPORTS_H
#define ASPEX_PRIVATE_MAINTENANCE_IMPORTS_H
#if defined(ASPEX_MAINTENANCE_MODULE)
#include "maintenance_module.h"
/* Include after the ordinary declarations. Algorithms remain shared with
 * the monolithic profile; this explicit table is their only Core dependency. */
#define ax_services (*ax_maintenance_imports->services)
#define ax_resource_scope ax_maintenance_imports->scope
#define ax_exchange_scope_volume ax_maintenance_imports->volume
#define ax_exchange_get_status ax_maintenance_imports->status
#define ax_exchange_prepare_primary ax_maintenance_imports->prepare
#define ax_services_volume_creation_check ax_maintenance_imports->creation_check
#define ax_exchange_stock_open ax_maintenance_imports->stock_open
#define ax_exchange_stock_close ax_maintenance_imports->stock_close
#define ax_exchange_stock_identity(...) ax_maintenance_imports->identity(__VA_ARGS__)
#define ax_exchange_sync ax_maintenance_imports->sync
#define ax_app_managed_surface ax_maintenance_imports->surface
#define ax_app_managed_redraw ax_maintenance_imports->redraw
#define ax_app_mem_alloc ax_maintenance_imports->allocate
#define ax_app_mem_free ax_maintenance_imports->release
#define ax_stock_allocate ax_maintenance_imports->stock_allocate
#define ax_stock_release ax_maintenance_imports->stock_release
#define ax_exchange_file_open ax_maintenance_imports->open
#define ax_exchange_file_read ax_maintenance_imports->read
#define ax_exchange_file_write ax_maintenance_imports->write
#define ax_exchange_file_size ax_maintenance_imports->size_of
#define ax_exchange_file_close ax_maintenance_imports->close
#define ax_exchange_stat ax_maintenance_imports->stat
#define ax_exchange_mkdir ax_maintenance_imports->mkdir
#define ax_exchange_rename ax_maintenance_imports->rename
#define ax_exchange_host_begin ax_maintenance_imports->host_begin
#define ax_exchange_host_read ax_maintenance_imports->host_read
#define ax_exchange_host_write ax_maintenance_imports->host_write
#define ax_exchange_host_eject ax_maintenance_imports->host_eject
#define ax_exchange_host_end ax_maintenance_imports->host_end
#define ax_sha256_begin ax_maintenance_imports->sha_begin
#define ax_sha256_update ax_maintenance_imports->sha_update
#define ax_sha256_end ax_maintenance_imports->sha_end
#endif
#endif
