from django.db.models.signals import post_save, post_migrate
from django.dispatch import receiver
from .models import Warehouse, WarehouseStock, Product

@receiver(post_save, sender=WarehouseStock)
def update_product_global_stock(sender, instance, **kwargs):
    """
    Whenever a specific warehouse stock changes, update the main Product.stock_quantity
    to reflect the total sum across all warehouses.
    """
    instance.product.calculate_total_stock()

def create_default_warehouse(sender, **kwargs):
    """
    Run after migrations.
    1. Check if any Warehouse exists. If not, create 'المخزن الرئيسي' (Main Warehouse).
    2. Check if Products have stock_quantity > 0 but NO WarehouseStock entries.
       If so, move that 'orphan' stock into the Main Warehouse.
    """
    if sender.name == 'products':
        # 1. Create Default Warehouse if needed
        if not Warehouse.objects.exists():
            main_wh = Warehouse.objects.create(
                name="المخزن الرئيسي",
                address="الفرع الرئيسي",
                is_active=True,
                is_sales_point=True
            )
            print("Created Default Warehouse: المخزن الرئيسي")
        else:
            main_wh = Warehouse.objects.first()

        # 2. Migrate existing global stock to WarehouseStock
        # Find products that have global stock but no warehouse entries
        products_with_stock = Product.objects.filter(stock_quantity__gt=0)
        
        count = 0
        for product in products_with_stock:
            # If this product has absolutely no warehouse records, assign its total to Main WH
            if not WarehouseStock.objects.filter(product=product).exists():
                WarehouseStock.objects.create(
                    product=product,
                    warehouse=main_wh,
                    quantity=product.stock_quantity
                )
                count += 1
        
        if count > 0:
            print(f"Migrated stock for {count} products to '{main_wh.name}'")