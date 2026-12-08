package com.example.insights.repository;

import com.example.insights.model.Customer;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface CustomerRepository extends JpaRepository<Customer, Long> {

    List<Customer> findBySegmentIgnoreCaseOrderByIdAsc(String segment);

    List<Customer> findAllByOrderByIdAsc();
}
