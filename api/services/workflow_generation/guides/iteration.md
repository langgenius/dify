# Iteration over an array

Use iteration for an independent transformation of each element. For state that changes
between passes, use a loop.

1. Create `node` with `node_type=iteration`, alias `it`, and config
   `{"iterator_selector":["rank","top3"],"output_selector":["map","content"]}`.
   The input must be an array. The output selector may name a later child.
2. Create child `map` with `parent=it`. Bind `{"name":"item","source":"it","output":"item"}`.
   Only children see `it.item` and `it.index`. For a code child returning text, declare
   `fields=[{"name":"content","type":"string"}]`.
3. Link `rank → it` outside and `it.start → map` inside. Entry IDs and inferred types belong
   to the editor. Omit `start_node_id`, `iterator_input_type` and `output_type`.
4. Link `it → merge` outside. Bind `source=it, output=output` for the collected array.
   Reuse a previous End by unlinking the obsolete path, linking `merge → end` and updating its outputs.
