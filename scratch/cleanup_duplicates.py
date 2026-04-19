import os
import sys
import django
from django.db.models import Count

# Set up core Django
sys.path.append('/root/wholesale-pos-system')
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "textile_pos.settings")
django.setup()

from financial.models import Transaction
from sales.models import Order

def cleanup():
    # Find all orders that have REFUND transactions indicating an edit happened
    edited_orders = Transaction.objects.filter(
        description__contains="إلغاء أوردر رقم"
    ).values_list('description', flat=True)

    order_ids = set()
    for desc in edited_orders:
        try:
            # Format is "إلغاء أوردر رقم #123 - السبب..."
            # Extract the ID carefully
            part = desc.split('#')[1]
            order_id = int(part.split(' ')[0])
            order_ids.add(order_id)
        except Exception as e:
            continue
            
    print(f"Found {len(order_ids)} orders that were historically edited.")
    
    fixed_count = 0
    for oid in order_ids:
        # Get all SALE and REFUND transactions for this order
        transactions = Transaction.objects.filter(
            description__contains=f"أوردر رقم #{oid}"
        ).order_by('-created_at')
        
        if not transactions.exists():
            continue
            
        # The latest created_at defines the final state
        # Since an order can have multiple payment methods, there might be multiple SALE transactions
        # at the exact same 'latest' timestamp. We keep all SALE transactions matching this timestamp.
        
        # Determine the timestamp of the latest SALE transaction
        latest_sale = transactions.filter(transaction_type='SALE').first()
        if not latest_sale:
            continue
            
        latest_time = latest_sale.created_at
        
        # Identify transactions to delete
        # We delete ALL REFUNDs
        # And we delete all SALEs that are strictly older than the latest_time batch
        
        to_delete = []
        kept = []
        for t in transactions:
            if t.transaction_type == 'REFUND':
                to_delete.append(t.id)
            elif t.transaction_type == 'SALE':
                # Django timestamps can have slight microsecond differences 
                # if saved independently in a loop. We allow a 5-second window.
                delta_seconds = abs((latest_time - t.created_at).total_seconds())
                if delta_seconds <= 5:
                    kept.append(t.id)
                else:
                    to_delete.append(t.id)
                    
        if to_delete:
            deleted_count, _ = Transaction.objects.filter(id__in=to_delete).delete()
            print(f"Order #{oid}: Deleted {deleted_count} obsolete transactions. Kept {len(kept)} recent SALE transaction(s).")
            fixed_count += 1
            
    print(f"\nCleanup Complete! Fixed duplicates for {fixed_count} orders.")

if __name__ == '__main__':
    cleanup()
