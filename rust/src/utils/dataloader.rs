//! Port of `lx_dtypes/utils/dataloader.py`: knowledge-base module load order.

use std::cmp::Reverse;
use std::collections::{BTreeSet, BinaryHeap, HashMap};

/// A collected module: its unique name and `depends_on`, in dict order.
pub type ModuleDependencies<'a> = (&'a str, &'a [String]);

/// `resolve_kb_module_load_order`: a topological order of `modules` that
/// follows `preferred_order` where dependencies allow.
///
/// Ready modules are taken by `(position in preferred_order, name)`; modules
/// absent from `preferred_order` sort after all preferred ones, by name.
/// Errors carry the messages of the Python `ValueError`s.
pub fn resolve_kb_module_load_order(
    modules: &[ModuleDependencies<'_>],
    preferred_order: &[String],
) -> Result<Vec<String>, String> {
    let position: HashMap<&str, usize> = modules
        .iter()
        .enumerate()
        .map(|(index, (name, _))| (*name, index))
        .collect();
    let mut dependents: Vec<BTreeSet<&str>> = vec![BTreeSet::new(); modules.len()];
    let mut indegree = vec![0_usize; modules.len()];
    for (index, (name, depends_on)) in modules.iter().enumerate() {
        for dependency in depends_on.iter() {
            let Some(&dependency_index) = position.get(dependency.as_str()) else {
                return Err(format!(
                    "Module '{name}' depends on '{dependency}', which was not collected for ordering.",
                ));
            };
            dependents[dependency_index].insert(name);
            indegree[index] += 1;
        }
    }

    // Later duplicates win, like building the Python dict.
    let preferred_index: HashMap<&str, usize> = preferred_order
        .iter()
        .enumerate()
        .map(|(index, name)| (name.as_str(), index))
        .collect();
    let priority = |name: &str| {
        let rank = preferred_index
            .get(name)
            .copied()
            .unwrap_or(preferred_index.len());
        Reverse((rank, name.to_owned()))
    };

    let mut heap: BinaryHeap<_> = modules
        .iter()
        .enumerate()
        .filter(|(index, _)| indegree[*index] == 0)
        .map(|(_, (name, _))| priority(name))
        .collect();
    let mut load_order = Vec::with_capacity(modules.len());
    while let Some(Reverse((_, node))) = heap.pop() {
        for dependent in &dependents[position[node.as_str()]] {
            let index = position[dependent];
            indegree[index] -= 1;
            if indegree[index] == 0 {
                heap.push(priority(dependent));
            }
        }
        load_order.push(node);
    }

    if load_order.len() != modules.len() {
        let loaded: BTreeSet<&str> = load_order.iter().map(String::as_str).collect();
        let unresolved: Vec<&str> = modules
            .iter()
            .map(|(name, _)| *name)
            .filter(|name| !loaded.contains(name))
            .collect::<BTreeSet<_>>()
            .into_iter()
            .collect();
        return Err(format!(
            "Circular dependency detected among modules: {}",
            unresolved.join(", ")
        ));
    }
    Ok(load_order)
}
