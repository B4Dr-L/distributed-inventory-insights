package com.example.inventory.grpc;

import com.example.inventory.model.InventoryItem;
import com.example.inventory.model.StockMovement;
import com.example.inventory.repository.InventoryItemRepository;
import com.example.inventory.repository.StockMovementRepository;
import io.grpc.Status;
import io.grpc.stub.StreamObserver;
import net.devh.boot.grpc.server.service.GrpcService;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import java.time.Instant;
import java.util.List;
import java.util.Locale;

@GrpcService
public class InventoryGrpcService extends InventoryServiceGrpc.InventoryServiceImplBase {

    private final InventoryItemRepository itemRepository;
    private final StockMovementRepository movementRepository;
    private final TransactionTemplate txTemplate;

    public InventoryGrpcService(
            InventoryItemRepository itemRepository,
            StockMovementRepository movementRepository,
            TransactionTemplate txTemplate
    ) {
        this.itemRepository = itemRepository;
        this.movementRepository = movementRepository;
        this.txTemplate = txTemplate;
    }

    @Override
    @Transactional(readOnly = true)
    public void getItemBySku(SkuRequest request, StreamObserver<ItemResponse> responseObserver) {
        String sku = request.getSku().trim();
        if (sku.isEmpty()) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("SKU must not be empty")
                    .asRuntimeException());
            return;
        }

        itemRepository.findBySkuIgnoreCase(sku).ifPresentOrElse(
                item -> {
                    responseObserver.onNext(toItemResponse(item));
                    responseObserver.onCompleted();
                },
                () -> responseObserver.onError(Status.NOT_FOUND
                        .withDescription("Inventory item not found for SKU: " + sku)
                        .asRuntimeException())
        );
    }

    @Override
    @Transactional(readOnly = true)
    public void listItems(ListItemsRequest request, StreamObserver<ItemListResponse> responseObserver) {
        String category = request.getCategory().trim();
        boolean lowStockOnly = request.getLowStockOnly();

        List<InventoryItem> items;
        if (lowStockOnly && !category.isEmpty()) {
            items = itemRepository.findLowStockItemsByCategory(category);
        } else if (lowStockOnly) {
            items = itemRepository.findLowStockItems();
        } else if (!category.isEmpty()) {
            items = itemRepository.findByCategoryIgnoreCaseOrderBySkuAsc(category);
        } else {
            items = itemRepository.findAllByOrderBySkuAsc();
        }

        ItemListResponse.Builder builder = ItemListResponse.newBuilder();
        for (InventoryItem item : items) {
            builder.addItems(toItemResponse(item));
        }

        responseObserver.onNext(builder.build());
        responseObserver.onCompleted();
    }

    @Override
    public void createItem(CreateItemRequest request, StreamObserver<ItemResponse> responseObserver) {
        String sku = request.getSku().trim().toUpperCase(Locale.ROOT);
        String name = request.getName().trim();
        String category = request.getCategory().trim();

        if (sku.isEmpty() || name.isEmpty() || category.isEmpty()) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("SKU, name, and category are required")
                    .asRuntimeException());
            return;
        }
        if (request.getUnitPrice() < 0 || request.getStockQuantity() < 0 || request.getReorderThreshold() < 0) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("Unit price, stock quantity, and reorder threshold must be non-negative")
                    .asRuntimeException());
            return;
        }

        // commit transaction before calling onNext/onCompleted so rapid follow-up reads see the write
        try {
            ItemResponse response = txTemplate.execute(status -> {
                if (itemRepository.existsBySkuIgnoreCase(sku)) {
                    throw Status.ALREADY_EXISTS
                            .withDescription("Inventory item already exists for SKU: " + sku)
                            .asRuntimeException();
                }

                InventoryItem saved = itemRepository.save(new InventoryItem(
                        sku,
                        name,
                        category,
                        request.getUnitPrice(),
                        request.getStockQuantity(),
                        request.getReorderThreshold()
                ));

                if (saved.getStockQuantity() > 0) {
                    movementRepository.save(new StockMovement(saved.getSku(), saved.getStockQuantity(), "RESTOCK", Instant.now()));
                }
                return toItemResponse(saved);
            });
            responseObserver.onNext(response);
            responseObserver.onCompleted();
        } catch (io.grpc.StatusRuntimeException ex) {
            responseObserver.onError(ex);
        }
    }

    @Override
    public void adjustStock(AdjustStockRequest request, StreamObserver<ItemResponse> responseObserver) {
        String sku = request.getSku().trim();
        int delta = request.getDelta();
        String reason = request.getReason().trim().isEmpty() ? "ADJUSTMENT" : request.getReason().trim().toUpperCase(Locale.ROOT);

        if (sku.isEmpty() || delta == 0) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("SKU is required and delta must be non-zero")
                    .asRuntimeException());
            return;
        }

        // commit transaction before replying so back-to-back stock adjustments never read stale stock
        try {
            ItemResponse response = txTemplate.execute(status -> {
                InventoryItem item = itemRepository.findBySkuIgnoreCase(sku).orElse(null);
                if (item == null) {
                    throw Status.NOT_FOUND
                            .withDescription("Inventory item not found for SKU: " + sku)
                            .asRuntimeException();
                }

                int updatedQty = item.getStockQuantity() + delta;
                if (updatedQty < 0) {
                    throw Status.FAILED_PRECONDITION
                            .withDescription("Insufficient stock for SKU " + item.getSku()
                                    + ": current=" + item.getStockQuantity() + ", requested delta=" + delta)
                            .asRuntimeException();
                }

                item.setStockQuantity(updatedQty);
                InventoryItem saved = itemRepository.save(item);
                movementRepository.save(new StockMovement(saved.getSku(), delta, reason, Instant.now()));
                return toItemResponse(saved);
            });
            responseObserver.onNext(response);
            responseObserver.onCompleted();
        } catch (io.grpc.StatusRuntimeException ex) {
            responseObserver.onError(ex);
        }
    }

    @Override
    @Transactional(readOnly = true)
    public void getStockMovements(SkuRequest request, StreamObserver<StockMovementListResponse> responseObserver) {
        String sku = request.getSku().trim();
        if (sku.isEmpty()) {
            responseObserver.onError(Status.INVALID_ARGUMENT
                    .withDescription("SKU must not be empty")
                    .asRuntimeException());
            return;
        }

        if (!itemRepository.existsBySkuIgnoreCase(sku)) {
            responseObserver.onError(Status.NOT_FOUND
                    .withDescription("Inventory item not found for SKU: " + sku)
                    .asRuntimeException());
            return;
        }

        List<StockMovement> movements = movementRepository.findBySkuIgnoreCaseOrderByCreatedAtDesc(sku);
        StockMovementListResponse.Builder builder = StockMovementListResponse.newBuilder();
        for (StockMovement m : movements) {
            builder.addMovements(StockMovementResponse.newBuilder()
                    .setId(m.getId())
                    .setSku(m.getSku())
                    .setDelta(m.getDelta())
                    .setReason(m.getReason())
                    .setCreatedAt(m.getCreatedAt().toString())
                    .build());
        }

        responseObserver.onNext(builder.build());
        responseObserver.onCompleted();
    }

    private ItemResponse toItemResponse(InventoryItem item) {
        return ItemResponse.newBuilder()
                .setId(item.getId())
                .setSku(item.getSku())
                .setName(item.getName())
                .setCategory(item.getCategory())
                .setUnitPrice(item.getUnitPrice())
                .setStockQuantity(item.getStockQuantity())
                .setReorderThreshold(item.getReorderThreshold())
                .setIsLowStock(item.isLowStock())
                .build();
    }
}
