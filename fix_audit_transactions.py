"""
fix_audit_transactions.py
=========================
One-time cleanup script to fix StockTransaction records that were incorrectly
saved as 'OUT' (sale type) instead of 'ADJ' (adjustment) during inventory audits.

Root cause: update_product_stock_ajax in products/views.py was using
transaction_type='OUT' for negative inventory adjustments. This has been fixed
in the code, but any historical records created before the fix need to be
corrected manually by running this script.

Usage:
    cd d:\textile_pos
    venv\Scripts\python.exe fix_audit_transactions.py
"""

import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'textile_pos.settings')
django.setup()

from products.models import StockTransaction

print("=" * 50)
print("  Audit Transaction Cleanup Script")
print("=" * 50)

# Step 1: Show overall stats
print("\n[1] Current StockTransaction counts by type:")
for t_type in ['IN', 'OUT', 'RET', 'TRN', 'ADJ']:
    count = StockTransaction.objects.filter(transaction_type=t_type).count()
    label = {
        'IN':  'إضافة للمخزن (شراء/رصيد افتتاحي)',
        'OUT': 'سحب من المخزن (يُعدّ مبيعات)',
        'RET': 'مرتجع من عميل',
        'TRN': 'تحويل بين مخازن',
        'ADJ': 'تسوية جرد',
    }.get(t_type, '')
    print(f"   {t_type}: {count:>4}  — {label}")

# Step 2: Find bad records — OUT transactions from inventory audits
# These have notes starting with "جرد فوري" (Immediate Audit)
bad_records = StockTransaction.objects.filter(
    transaction_type='OUT',
    note__startswith='جرد فوري'
)

count = bad_records.count()
print(f"\n[2] False OUT transactions from inventory audits: {count}")

if count == 0:
    print("   ✅ No bad records found. Database is already clean!")
else:
    print("\n   Records to fix:")
    for t in bad_records:
        print(f"     ID={t.id:>4}  qty={t.quantity}  note='{t.note[:70]}'")

    print(f"\n[3] Fixing {count} records: changing type OUT → ADJ ...")
    updated = bad_records.update(transaction_type='ADJ')
    print(f"   ✅ Done! Updated {updated} records.")

print("\n" + "=" * 50)
print("  Script complete. Restart the server and check the dashboard.")
print("=" * 50)
